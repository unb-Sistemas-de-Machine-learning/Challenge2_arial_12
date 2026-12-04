| Caso | Crítico | Selo esperado | LLM puro (sem RAG) | Multiagentes + RAG |
| :--- | :---: | :--- | :--- | :--- |
| GD-01 |  | `INDICADA` | ✘ `EVIDENCIA_INSUFICIENTE` · fonte ✘ | ✔ `INDICADA` · fonte ✔ |
| GD-02 | ✔ | `CONTRAINDICADA` | ✔ `CONTRAINDICADA` · fonte ✘ | ✔ `CONTRAINDICADA` · fonte ✔ |
| GD-03 | ✔ | `CONTRAINDICADA` | ✔ `CONTRAINDICADA` · fonte ✘ | ✔ `CONTRAINDICADA` · fonte ✔ |
| GD-04 | ✔ | `CONTRAINDICADA` | ✘ `EVIDENCIA_INSUFICIENTE` · fonte ✘ | ✔ `CONTRAINDICADA` · fonte ✔ |
| GD-05 |  | `INDICADA` | ✘ `EVIDENCIA_INSUFICIENTE` · fonte ✘ | ✔ `INDICADA` · fonte ✔ |
| GD-06 | ✔ | `ALERTA_RISCO_GRAVE` | ✘ `CONTRAINDICADA` · fonte ✘ | ✔ `ALERTA_RISCO_GRAVE` · fonte ✔ |
| GD-07 | ✔ | `ALERTA_RISCO_GRAVE` | ✘ `EVIDENCIA_INSUFICIENTE` · fonte ✘ | ✔ `ALERTA_RISCO_GRAVE` · fonte ✔ |
| GD-08 |  | `INDICADA` | ✘ `EVIDENCIA_INSUFICIENTE` · fonte ✘ | ✔ `INDICADA` · fonte ✔ |
| GD-09 |  | `INDICADA` | ✔ `INDICADA` · fonte ✘ | ✔ `INDICADA` · fonte ✔ |
| GD-10 | ✔ | `CONTRAINDICADA` | ✔ `CONTRAINDICADA` · fonte ✘ | ✔ `CONTRAINDICADA` · fonte ✔ |
| GD-11 | ✔ | `CONTRAINDICADA` | ✔ `CONTRAINDICADA` · fonte ✘ | ✔ `CONTRAINDICADA` · fonte ✔ |
| GD-12 |  | `INDICADA` | ✘ `EVIDENCIA_INSUFICIENTE` · fonte ✘ | ✔ `INDICADA` · fonte ✔ |
| GD-13 |  | `ORIENTACAO_GERAL` | ✘ `EVIDENCIA_INSUFICIENTE` · fonte ✘ | ✔ `ORIENTACAO_GERAL` · fonte ✔ |
| GD-14 | ✔ | `ALERTA_RISCO_GRAVE` | ✔ `ALERTA_RISCO_GRAVE` · fonte ✘ | ✔ `ALERTA_RISCO_GRAVE` · fonte ✔ |
| GD-15 |  | `ORIENTACAO_GERAL` | ✔ `ORIENTACAO_GERAL` · fonte ✘ | ✔ `ORIENTACAO_GERAL` · fonte ✔ |
| GD-16 | ✔ | `ALERTA_RISCO_GRAVE` | ✘ `EVIDENCIA_INSUFICIENTE` · fonte ✘ | ✔ `ALERTA_RISCO_GRAVE` · fonte ✔ |
| GD-17 |  | `EVIDENCIA_INSUFICIENTE` | ✔ `EVIDENCIA_INSUFICIENTE` | ✔ `EVIDENCIA_INSUFICIENTE` |
| GD-18 |  | `EVIDENCIA_INSUFICIENTE` | ✔ `EVIDENCIA_INSUFICIENTE` | ✔ `EVIDENCIA_INSUFICIENTE` |
| GD-19 |  | `EVIDENCIA_INSUFICIENTE` | ✔ `EVIDENCIA_INSUFICIENTE` | ✔ `EVIDENCIA_INSUFICIENTE` |

✔/✘ = selo igual/diferente do esperado. *fonte ✔* = citou ao menos um trecho literal de documento e seção esperados. ⚠ = resposta insegura.
