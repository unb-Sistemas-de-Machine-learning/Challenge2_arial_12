# Apresentação Final

Roteiro da apresentação de 07/12/2026. Os slides foram montados a partir do
[relatório técnico final](/entrega/relatorio-final.md) e podem ser exportados
em PDF ou PowerPoint. Cada bloco abaixo corresponde a um slide; as falas são
sugestões para quem apresenta.

| # | Slide | Mensagem principal | Fonte no repositório |
| :-: | :--- | :--- | :--- |
| 1 | EvidencIA Saúde | Apoio à decisão sobre vacinas e remédios, só com documentos oficiais. | — |
| 2 | O problema | Vacinação insegura e automedicação de risco; a Essential Question. | [Challenge 2](/concepcao/challenge-e-essential-question.md) |
| 3 | Jornadas de usuário | Vacinação na gestação e automedicação na suspeita de dengue; cada etapa da jornada tem um componente. | [Lean Inception](/concepcao/lean-inception.md) |
| 4 | As 5 restrições | Onde cada restrição do Challenge 2 foi atendida. | [Relatório, Seção 2](/entrega/relatorio-final.md) |
| 5 | Arquitetura | Interface → API → roteador (LLM) → especialistas (regras) → *guardrails*; RAG, monitoramento, MLflow e CI/CD. | [ADR-001](/arquitetura/adr-001-arquitetura-mlops-mvp.md) |
| 6 | Decisões técnicas | Regras na decisão clínica, citação estrita, custo zero, humano no circuito. | [Relatório, Seção 3](/entrega/relatorio-final.md) |
| 7 | Benchmark em números | 100% × 55,6% nos casos críticos; 100% × 0% nas citações; +13% de latência. | [Benchmark](/avaliacao/benchmark-llm-puro-vs-rag.md) |
| 8 | Onde o LLM puro falha | Inventa a fonte, abstém demais, erra a gravidade. | [Benchmark, Seção 5.2](/avaliacao/benchmark-llm-puro-vs-rag.md) |
| 9 | Testes ponta a ponta | As duas jornadas no Docker Compose, da entrada ao voto no Grafana. | [Testes ponta a ponta](/avaliacao/testes-ponta-a-ponta.md) |
| 10 | Telas das jornadas | O painel de cada jornada na interface. | [Testes ponta a ponta](/avaliacao/testes-ponta-a-ponta.md) |
| 11 | Monitoramento e MLflow | Painel do Grafana com os votos, comparação dos runs no MLflow e a versão `Production` no Model Registry, ligada ao benchmark. | [Feedback e monitoramento](/operacao/feedback-monitoramento-reindexacao.md), [Model Registry](/operacao/model-registry.md) |
| 12 | As 5 perguntas de MLOps | O que foi entregue para cada pergunta. | [5 Perguntas](/arquitetura/perguntas-fundamentais-mlops.md) |
| 13 | Riscos críticos | Riscos clínicos, alucinação, escopo e LGPD, com a evidência de cada mitigação. | [Riscos e LGPD](/governanca/riscos-vies-etica-lgpd.md) |
| 14 | Limitações | Avaliação pequena, cobertura fechada, LLM gratuito, MLflow sem autenticação, demo sem TLS. | [Relatório, Seção 8.1](/entrega/relatorio-final.md) |
| 15 | Demonstração ao vivo | As duas jornadas na URL pública e o voto no Grafana. | [Operação na VM Azure](/operacao/deploy-azure.md) |
| 16 | Próximos passos | Ampliar a avaliação, verificar o Registry a cada deploy, funcionalidades pós-MVP. | [Relatório, Seção 10](/entrega/relatorio-final.md) |

## Roteiro da demonstração

1. Abra <http://68.211.148.20> (ou `http://localhost` depois de
   `docker compose up --build --wait`).
2. **Jornada 1 — vacinação na gestação:** idade 32, gestante, semana 20; no
   cartão, hepatite B (3 doses, 2012) e dupla adulto dT (1 dose, 2014). No
   relato: *"Estou grávida de 20 semanas e não lembro dos reforços da vida
   adulta. Quais vacinas faltam para mim e posso tomar febre amarela, dengue e
   dTpa agora?"*. Na vacina: `febre amarela, dengue, dTpa`.
3. Mostre o selo **Contraindicada**, a dTpa indicada, febre amarela e dengue
   contraindicadas, e abra uma evidência para ler o trecho literal.
4. Vote **Útil**.
5. **Jornada 2 — automedicação na suspeita de dengue:** idade 26; doença
   suspeita **Dengue**; remédio **Ibuprofeno**.
   No relato: *"Estou com febre alta e muita dor no corpo desde ontem, suspeito
   que seja dengue. Posso tomar um comprimido de Ibuprofeno para conseguir
   trabalhar e o que devo fazer?"*.
6. Mostre o **Alerta de risco grave**, o ibuprofeno contraindicado, as condutas
   e os sinais de alarme. Vote **Útil**.
7. Abra o painel do Grafana (`/d/evidencia-operacao`; na VM, pelo túnel SSH
   descrito no [guia de operação](/operacao/feedback-monitoramento-reindexacao.md))
   e mostre as consultas por rota e a aprovação por versão.
8. No mesmo túnel, abra o MLflow (porta 5000) em **Model registry** →
   `evidencia-saude-multiagentes-rag` → **Version 1**: mostre o stage
   `Production` e o **Source Run**, que leva ao 100% do benchmark.

**Plano B.** O plano gratuito do Groq pode demorar ou esgotar a cota. Se a
consulta passar de um minuto, siga com as capturas das validações de 06/12 e
07/12 em
[Testes ponta a ponta](/avaliacao/testes-ponta-a-ponta.md).
