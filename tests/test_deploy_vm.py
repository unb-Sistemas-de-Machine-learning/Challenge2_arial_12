"""Executa o script de deploy com Docker simulado, sem SSH nem serviços reais."""

import json
import os
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "scripts/deploy-vm.sh"
REVISION = "a" * 40
OLD_IMAGE = "sha256:" + "b" * 64
pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Deploy em VM Linux")


@pytest.fixture
def deploy(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    (app / ".env").write_text("GROQ_API_KEY=segredo-ficticio\nUI_PORT=80\n")
    (app / "docker-compose.yml").write_text("compose-anterior\n")
    (app / "REVISION").write_text("revisao-anterior\n")
    monitoramento_anterior = app / "infra/monitoramento/prometheus"
    monitoramento_anterior.mkdir(parents=True)
    (monitoramento_anterior / "prometheus.yml").write_text("monitoramento-anterior\n")
    release = tmp_path / "release"
    release.mkdir()
    source = tmp_path / "source"
    source.mkdir()
    (source / "docker-compose.yml").write_text("compose-novo\n")
    (source / "README.md").write_text("nova-documentacao\n")
    infra = source / "infra/monitoramento"
    (infra / "prometheus").mkdir(parents=True)
    (infra / "grafana/dashboards").mkdir(parents=True)
    (infra / "prometheus/prometheus.yml").write_text("monitoramento-novo\n")
    (infra / "grafana/dashboards/operacao.json").write_text("{}")
    with tarfile.open(release / "source.tar.gz", "w:gz") as pacote:
        for arquivo in source.iterdir():
            pacote.add(arquivo, arcname=arquivo.name)
    import gzip

    (release / "image.tar.gz").write_bytes(gzip.compress(b"imagem-simulada"))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    sudo = bin_dir / "sudo"
    sudo.write_text(
        """#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
assert args[:2] == ['-n', 'docker']
args = args[2:]
with open(os.environ['FAKE_LOG'], 'a') as log:
    log.write(json.dumps(args) + '\\n')
if args == ['load']:
    sys.stdin.buffer.read()
    sys.exit(1 if os.environ.get('FAIL_LOAD') else 0)
if args[0] == 'inspect':
    print('sha256:' + 'b' * 64)
if args[0] == 'compose' and 'ps' in args:
    print('container-anterior')
if args[0] == 'compose' and 'exec' in args and os.environ.get('FAIL_MONITORING'):
    sys.exit(1)
if args[0] == 'compose' and 'up' in args and os.environ.get('FAIL_START'):
    marker = Path(os.environ['FAKE_LOG'] + '.falhou')
    if os.environ['FAIL_START'] == 'sempre' or not marker.exists():
        marker.touch()
        sys.exit(1)
"""
    )
    sudo.chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "EVIDENCIA_APP_DIR": str(app),
        "FAKE_LOG": str(tmp_path / "docker.log"),
    }

    def executar(**variaveis):
        return subprocess.run(
            ["bash", str(SCRIPT), REVISION, str(release)],
            env={**env, **variaveis},
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )

    def chamadas():
        return [
            json.loads(linha)
            for linha in Path(env["FAKE_LOG"]).read_text().splitlines()
        ]

    return app, release, executar, chamadas


def test_deploy_publica_revisao_depois_da_saude_e_preserva_env(deploy):
    app, release, executar, chamadas = deploy
    segredo = (app / ".env").read_bytes()
    resultado = executar()
    assert resultado.returncode == 0, resultado.stderr
    assert (app / "REVISION").read_text() == REVISION + "\n"
    assert (app / ".env").read_bytes() == segredo
    assert (app / "docker-compose.yml").read_text() == "compose-novo\n"
    assert (app / "README.md").is_file()
    assert not (release / "image.tar.gz").exists()
    inicio = next(c for c in chamadas() if c[0] == "compose" and "up" in c)
    assert "--wait" in inicio
    assert "--no-build" in inicio
    assert "src.api.verificar_monitoramento" in chamadas()[-1]
    assert (
        app / "infra/monitoramento/prometheus/prometheus.yml"
    ).read_text() == "monitoramento-novo\n"


def test_falha_de_saude_restaura_imagem_e_compose_anteriores(deploy):
    app, _, executar, chamadas = deploy
    segredo = (app / ".env").read_bytes()
    resultado = executar(FAIL_START="uma-vez")
    assert resultado.returncode == 1
    assert "Versão anterior restaurada" in resultado.stderr
    assert (app / "REVISION").read_text() == "revisao-anterior\n"
    assert (app / "docker-compose.yml").read_text() == "compose-anterior\n"
    assert (app / ".env").read_bytes() == segredo
    assert ["tag", OLD_IMAGE, "evidencia-saude:latest"] in chamadas()
    assert len([c for c in chamadas() if c[0] == "compose" and "up" in c]) == 2


def test_falha_de_coleta_restaura_configuracao_anterior(deploy):
    app, _, executar, chamadas = deploy
    resultado = executar(FAIL_MONITORING="1")
    assert resultado.returncode == 1
    assert "Versão anterior restaurada" in resultado.stderr
    assert (app / "REVISION").read_text() == "revisao-anterior\n"
    assert (
        app / "infra/monitoramento/prometheus/prometheus.yml"
    ).read_text() == "monitoramento-anterior\n"
    assert any("--remove-orphans" in c for c in chamadas())


def test_falha_do_rollback_e_reportada_sem_marcar_sucesso(deploy):
    app, _, executar, _ = deploy
    resultado = executar(FAIL_START="sempre")
    assert resultado.returncode == 1
    assert "rollback falhou" in resultado.stderr
    assert (app / "REVISION").read_text() == "revisao-anterior\n"


def test_imagem_corrompida_nao_altera_versao_em_execucao(deploy):
    app, _, executar, chamadas = deploy
    resultado = executar(FAIL_LOAD="1")
    assert resultado.returncode != 0
    assert (app / "docker-compose.yml").read_text() == "compose-anterior\n"
    assert (app / "REVISION").read_text() == "revisao-anterior\n"
    assert not any(c[0] == "compose" and "up" in c for c in chamadas())


def test_bloqueia_atualizacoes_simultaneas(deploy):
    import fcntl

    app, _, executar, _ = deploy
    with (app / ".deploy.lock").open("w") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX | fcntl.LOCK_NB)
        resultado = executar()
    assert resultado.returncode == 1
    assert "Outro deploy" in resultado.stderr
    assert (app / "REVISION").read_text() == "revisao-anterior\n"


def test_rejeita_revisao_invalida_antes_de_tocar_na_vm(tmp_path):
    resultado = subprocess.run(
        ["bash", str(SCRIPT), "main;comando", str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert resultado.returncode == 2
    assert "Revisão inválida" in resultado.stderr
