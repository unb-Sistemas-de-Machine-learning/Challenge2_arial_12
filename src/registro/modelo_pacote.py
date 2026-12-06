"""Modelo pyfunc do pacote registrado (issue #20), no formato *models from code*.

O MLflow copia este arquivo para dentro do modelo registrado, então ele só
depende do ``mlflow``. O modelo não responde consultas, porque a API usa o
código da imagem. Ele devolve a configuração do pacote, para conferir o que
está em produção::

    import mlflow
    modelo = mlflow.pyfunc.load_model("models:/evidencia-saude-multiagentes-rag@production")
    modelo.predict([])  # [{"versao_prompt": ..., "hash_indice": ..., ...}]

Os prompts e o manifesto ficam em ``artifacts/pacote/`` do modelo.
"""

import json
from pathlib import Path
from typing import Any

import mlflow
from mlflow.pyfunc import PythonModel


class PacoteEvidencia(PythonModel):
    def load_context(self, context):
        caminho = Path(context.artifacts["pacote"]) / "configuracao.json"
        self.configuracao = json.loads(caminho.read_text(encoding="utf-8"))

    def predict(
        self, context, model_input: list[str], params=None
    ) -> list[dict[str, Any]]:
        return [self.configuracao]


mlflow.models.set_model(PacoteEvidencia())
