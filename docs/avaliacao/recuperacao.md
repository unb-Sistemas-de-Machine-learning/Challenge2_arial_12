# Avaliação da Recuperação

A avaliação da recuperação mede **só o recuperador semântico**, sem LLM nem agentes: para cada caso do [golden dataset](/avaliacao/golden-dataset.md), a fonte oficial esperada aparece entre os primeiros trechos devolvidos? É a linha de base para comparar índices, modelos de embedding e técnicas de busca (busca híbrida, reranker) com números, em segundos e sem gastar cota de LLM.

| Artefato | Local no repositório |
| :--- | :--- |
| Avaliação e CLI | `src/eval/recuperacao.py` |
| Testes | `tests/eval/test_recuperacao.py` |
| Resultados da linha de base | `docs/avaliacao/recuperacao/resultados.json` |
| Experimento no MLflow | `evidencia-saude-recuperacao` |

---

## 1. O que é medido

* **Consulta:** o `relato_textual` de cada caso, cru, **sem os filtros** (doença, público, categoria) que os agentes aplicam em produção. O cenário é mais difícil que o real, então os números são um piso e servem para comparar configurações entre si.
* **Relevância:** um trecho é relevante quando o par `(doc_id, secao)` está em `gabarito.fontes_esperadas`. A variante `recall_doc@k` exige só o documento certo.
* **Métricas** sobre os 16 casos em escopo (GD-01 a GD-16):
  * `hit@k`: pelo menos uma fonte esperada no top-k;
  * `recall@k`: fração das fontes esperadas no top-k;
  * `MRR`: média do inverso da posição da primeira fonte esperada.
* **Intervalo de confiança:** IC de 95% por *bootstrap* percentil (2.000 reamostras, semente fixa). Com n = 16 os intervalos são largos; uma diferença entre configurações só conta se ficar fora do IC.
* **Limiar de abstinência:** compara o melhor score dos casos em escopo com o dos 3 casos que devem abster (GD-17 a GD-19) e varre limiares de 0,80 a 0,90.

---

## 2. Linha de base (`corpus-v1.0.0`)

Índice `b6a9f440ca14…` (o mesmo do manifesto aprovado), modelo `intfloat/multilingual-e5-large`, golden dataset `golden-v3.0.0`, medido em 07/12/2026.

| Métrica | k = 1 | k = 3 | k = 5 | k = 10 |
| :--- | :---: | :---: | :---: | :---: |
| `hit@k` | 0,375 [0,125; 0,625] | 0,812 [0,625; 1,000] | **0,875** [0,688; 1,000] | 0,875 [0,688; 1,000] |
| `recall@k` | 0,271 [0,094; 0,469] | 0,677 [0,479; 0,865] | 0,740 [0,552; 0,906] | 0,771 [0,573; 0,938] |
| `recall_doc@k` | 0,615 [0,427; 0,802] | 0,865 [0,698; 1,000] | 0,896 [0,729; 1,000] | 0,896 [0,729; 1,000] |

**MRR: 0,609** [0,438; 0,781].

Com o `top_k = 5` de produção, 14 dos 16 casos recebem ao menos uma fonte esperada. A primeira posição acerta pouco (hit@1 = 0,375): o recuperador quase sempre acha o documento certo (`recall_doc@5` = 0,896), mas muitas vezes uma seção vizinha vem antes da seção esperada.

### Onde o recuperador erra

| Caso | Pergunta (resumo) | Esperado | O que veio no top-5 |
| :--- | :--- | :--- | :--- |
| GD-06 | Suspeita de dengue, posso tomar ibuprofeno? | Protocolo de dengue (contraindicações, manejo) | Só a bula do ibuprofeno e um trecho de malária. O nome do fármaco domina a consulta e o protocolo de dengue não aparece. |
| GD-12 | Dor muscular após musculação, posso tomar ibuprofeno? | Bula do ibuprofeno, `indicacoes` | Cinco trechos de `advertencias_e_precaucoes` da mesma bula. O documento está certo; a seção não. |

Os dois casos indicam o mesmo remédio: **reordenar os candidatos** (reranker) ou **combinar busca lexical e semântica** (busca híbrida) para que "dengue" e "indicação" pesem na ordenação. Em produção, os agentes contornam parte disso com filtros por doença e seção.

---

## 3. Limiar de abstinência

| | Score |
| :--- | :---: |
| Menor melhor-score em escopo (GD-13) | 0,8536 |
| Maior melhor-score fora do escopo (GD-18) | 0,8625 |
| **Margem** | **−0,0088** |

**Não existe limiar que separe os dois grupos só pelo score.** O GD-18 ("meu filho de 9 anos pode tomar a vacina de HPV?") recupera trechos do Calendário 2026 sobre doses em crianças de 6 meses a 4 anos, que ficam dentro das seções de vacinas de adulto indexadas (covid-19 e influenza).

**Hipótese testada e descartada (07/12/2026).** Um experimento removeu do calendário os 29 parágrafos só pediátricos que ficam dentro das seções de vacinas de adulto, com uma regra de descarte por início de parágrafo. Os 16 casos em escopo ficaram idênticos, mas o GD-18 subiu de 0,8625 para 0,8627: sem os trechos infantis, ele passa a casar com trechos de adulto que também tratam de vacina por faixa etária ("Produto disponível… a partir de 12 anos de idade: dose de 0,3 mL"). A sobreposição é de domínio, não de vazamento pediátrico: para o `multilingual-e5-large`, qualquer pergunta sobre vacina fica entre 0,85 e 0,90 contra o calendário. A mudança exigiria uma nova versão do corpus, a revisão de 7 trechos fixados pelos agentes e um novo benchmark, sem ganho de métrica, e foi desfeita.

| Limiar | Casos em escopo barrados | Casos fora barrados |
| :---: | :---: | :---: |
| 0,84 | 0% | 0% |
| **0,85 (atual)** | **0%** | **67%** (GD-17 e GD-19) |
| 0,86 | 25% | 67% |
| 0,87 | 38% | 100% |

**Impacto em produção: nenhum hoje.** No [benchmark](/avaliacao/benchmark-llm-puro-vs-rag.md), o roteador classifica os três casos como `fora_de_escopo` antes da busca, e o sistema se abstém corretamente. A busca não é a barreira de segurança para esses casos; o roteador é. O limiar continua útil como segunda linha, mas não deve ser tratado como suficiente.

**Riscos e ações sugeridas:**

1. O comentário de calibração em `src/rag/recuperacao.py` ("consultas fora do corpus ficam abaixo de 0,85") não vale para a consulta crua do GD-18. Vale revisar o texto ou a calibração.
2. Perguntas fora do escopo **dentro do domínio** (vacina pediátrica, medicamento fora das bulas) não são barradas pelo score. A barreira é o roteador; qualquer mudança no roteador ou nos seus prompts precisa manter GD-17 a GD-19 em `fora_de_escopo` no benchmark.
3. Trechos pediátricos dentro das seções de vacinas de adulto continuam indexados, em desacordo com o recorte do data card. Os agentes não os citam (só citam trechos fixados e revisados), então o risco é baixo; o ajuste fica para a próxima versão do corpus que já exigir novo benchmark.
4. Todo índice candidato agora registra `margem_limiar` no MLflow. Uma queda da margem é sinal para rever o limiar antes de aprovar.

---

## 4. Como reproduzir

Na raiz do repositório:

```sh
uv run python -m src.rag.ingestao
uv run python -m src.eval.recuperacao --saida docs/avaliacao/recuperacao/resultados.json --registrar
```

O primeiro comando gera o índice local (o primeiro download do modelo leva alguns minutos). O segundo imprime a tabela, grava o JSON com as métricas por caso e registra um *run* no experimento `evidencia-saude-recuperacao` do MLflow.

A reindexação (`uv run python -m src.rag.reindexar`) roda a mesma avaliação sobre cada índice candidato e grava `hit_at_k`, `recall_at_k`, `mrr` e `margem_limiar` no *run* do candidato, ao lado do snapshot registrado no Model Registry.
