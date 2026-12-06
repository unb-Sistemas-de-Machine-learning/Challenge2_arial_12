"""Confere o Grafana e a primeira coleta da API sem chamar o LLM."""

import json
from time import monotonic, sleep
from urllib.parse import urlencode
from urllib.request import urlopen


def verificar(timeout: float = 50) -> None:
    prazo = monotonic() + timeout
    query = urlencode({"query": 'up{job="api"} * evidencia_api_saudavel{job="api"}'})
    while True:
        try:
            with urlopen("http://grafana:3000/api/health", timeout=5) as http:
                grafana = json.load(http)
            with urlopen(
                f"http://prometheus:9090/api/v1/query?{query}", timeout=5
            ) as http:
                prometheus = json.load(http)
            amostras = prometheus.get("data", {}).get("result", [])
            if grafana.get("database") == "ok" and any(
                item["value"][1] == "1" for item in amostras
            ):
                return
        except (OSError, ValueError):
            pass
        if monotonic() >= prazo:
            raise RuntimeError("Grafana ou coleta da API pelo Prometheus indisponível.")
        sleep(3)


if __name__ == "__main__":
    verificar()
