# Validação da API e do Docker — 04/12/2026

A branch `feat/21-api-e-docker` foi validada com a imagem `evidencia-saude`,
base vetorial dos 11 PDFs oficiais e Groq (`openai/gpt-oss-20b`) real.
A chave foi fornecida apenas pelo `.env`, ignorado pelo Git e pelo Docker.

## Como reproduzir

1. Copie `.env.example` para `.env` e preencha `GROQ_API_KEY`.
2. Execute `UI_PORT=8090 API_PORT=8001 docker compose up --build -d`.
3. Confira `http://localhost:8001/health` e abra `http://localhost:8090`.
4. Preencha os dois exemplos da Seção 3 do
   [contrato](../arquitetura/contrato-json-e-metadados-rag.md): Mariana,
   gestante de 20 semanas com histórico de hepatite B e dT; Pedro,
   com suspeita de dengue e dúvida sobre ibuprofeno.
5. Consulte cada caso e confira o selo. A resposta completa pode ser consultada
   também em `POST /api/v1/consultar` pelo Swagger em `/docs`.
6. Envie `POST /api/v1/feedback` com o `request_id` da resposta e
   `avaliacao: "UTIL"`; o retorno esperado é 201.
7. Encerre com `docker compose down` quando terminar.

## Resultado observado

| Verificação | Resultado |
|---|---|
| API `/health` | 200, `status=ok`, `base_vetorial=ok` |
| Interface e comunicação interna com a API | Disponíveis nas portas 8090 e 8001 |
| Mariana, API real | 200, `CONTRAINDICADA`, 12 evidências, contrato `SaidaConsulta` válido |
| Pedro, API real | 200, `ALERTA_RISCO_GRAVE`, 6 evidências, contrato `SaidaConsulta` válido |
| Mariana e Pedro pelo navegador (Chrome/Playwright) | Selos esperados, sem modo demonstração e sem exceção Streamlit |
| Feedback dos dois casos pela API | 201, `status=registrado` |
| Ruff, formatação e `uv lock --check` | Aprovados |
| Suíte local | 424 testes passaram, 2 ignorados |

A resposta estruturada da Mariana incluiu dTpa entre as vacinas indicadas e
febre amarela/dengue entre as contraindicadas. A de Pedro incluiu ibuprofeno
contraindicado, condutas e sinais de alarme. Esses resultados registram o
comportamento do software nos exemplos sintéticos; não são um benchmark
completo nem substituem a avaliação da issue #18.

## Dependência do painel

Esta branch contém a interface anterior ao PR #36: ela apresenta o selo e o
resumo da resposta, mas ainda não apresenta as evidências e os itens detalhados.
O resumo pode ser genérico ou destacar apenas o primeiro item. A apresentação
completa das jornadas depende da integração do painel da issue #17 (PR #36).
O feedback foi validado pela API; não há botão de feedback nesta interface.
