[README](../../README.pt-BR.md) · [Uso](usage.md) · [Fontes](sources.md) · [Configuração](configuration.md) · [Arquitetura](architecture.md) · [Operação](operations.md) · [Desenvolvimento](development.md) · [English](../configuration.md)

# Configuração

A configuração completa fica em [`config/config.yaml`](../../config/config.yaml); não há herança de
configuração. Para usar uma cópia local não rastreada, copie o arquivo para
`config/config.local.yaml` e defina `SIEVE_CONFIG_FILE=./config/config.local.yaml` em `.env`; o
Compose o monta somente para leitura.

Valores completos do YAML aceitam `${VARIAVEL:-padrao}`, e o padrão define o tipo: padrões numéricos
e booleanos exigem valores desses tipos, padrões textuais continuam strings (inclusive `off`).
`${VARIAVEL}` sem padrão exige uma variável não vazia. O Compose passa o `.env` por `env_file`;
execuções locais precisam exportar as variáveis. Segredos ficam como nomes de variáveis em campos
`*_env`.

## Variáveis de ambiente

| Variável | Padrão | Função |
| --- | --- | --- |
| `GEMINI_API_KEY` | obrigatória | Chave do Gemini; a pesquisa exige chave paga |
| `TELEGRAM_BOT_TOKEN` | obrigatória | Bot de entrega e preferências |
| `TELEGRAM_ADMIN_USER_ID` | obrigatória | ID numérico do administrador no Telegram |
| `TELEGRAM_API_ID`, `TELEGRAM_API_HASH` | — | Conta de usuário, só para ler grupos |
| `SIEVE_PREFERENCES_ENABLED` | `false` | Bot de preferências |
| `SIEVE_PELANDO_ENABLED` | `false` | Fonte Pelando |
| `SIEVE_TELEGRAM_ENABLED` | `false` | Fonte Telegram |
| `SIEVE_GEMINI_MODEL` | `gemini-3.5-flash-lite` | Modelo de todas as chamadas ao Gemini, exceto a pesquisa quando definida |
| `SIEVE_GEMINI_EVALUATION_ENABLED` | `true` | Gemini decide promoções incertas |
| `SIEVE_GEMINI_PRESENTATION_ENABLED` | `true` | Gemini organiza os dados do cartão |
| `SIEVE_GEMINI_RESEARCH_ENABLED` | `false` | Pesquisa de produto com fontes |
| `SIEVE_GEMINI_RESEARCH_CAP` | `25` | Relatórios de pesquisa por dia do Pacífico |
| `SIEVE_GEMINI_RESEARCH_MODEL` | vazio | Modelo só da pesquisa (vazio = `SIEVE_GEMINI_MODEL`) |
| `SIEVE_GEMINI_RESEARCH_THINKING_LEVEL` | vazio | `minimal`, `low`, `medium` ou `high` na pesquisa (vazio = `thinking_level`) |
| `SIEVE_GEMINI_DAILY_CAP` | `400` | Todos os pedidos ao Gemini por dia do Pacífico |
| `SIEVE_BM25_THRESHOLD` | `2.0` | Limiar inferior do BM25 |
| `SIEVE_BM25_AUTO_FORWARD_THRESHOLD` | `7.0` | Limiar superior do BM25 |
| `SIEVE_BM25_AUTO_FORWARD_MODE` | `shadow` | `off`, `shadow` ou `live` |
| `SIEVE_PELANDO_SETTLE_SECONDS` | `0` | Espera antes de avaliar uma oferta nova do Pelando |
| `SIEVE_PELANDO_COOLING_WINDOW_SECONDS` | `600` | Acompanhar cartões do Pelando entregues; 0 desliga |
| `SIEVE_DELIVERY_DEDUP_SECONDS` | `86400` | Não repetir uma oferta ao usuário, salvo se mais barata; 0 desliga |
| `SIEVE_LOG_LEVEL` | `INFO` | Nível de log |
| `SIEVE_CONFIG` / `SIEVE_CONFIG_FILE` | — | Caminho da config na CLI / arquivo do host montado pelo Compose |

Os padrões são os do `config/config.yaml`; o `.env.example` liga o bot, o Pelando e a pesquisa.

## Seções do YAML

| Bloco | Chaves principais |
| --- | --- |
| `runtime` | `queue_capacity`, `memory_limit_mb`, `failure_alert_threshold`, `llm_outage_alert_seconds`, `shutdown_timeout_seconds` |
| `state` | `path`, `media_path`, retenção, limites de corpus e tentativas, `delivery_dedup_seconds` |
| `pipeline` | `gemini_evaluation_enabled`, limiares, modo e auditoria do BM25, `exceptional_temperature`, perfil, aliases, regras |
| `evaluator` | Factory do avaliador e seu `max_output_tokens` |
| `gemini` | Chave, modelo, apresentação e pesquisa, `research_sources`, limites diários, por estágio e por minuto, limites dos estágios |
| `preferences` | Ativação, variável do administrador, `max_users`, polling, validade das confirmações, limites de estado |
| `sink` | Factory, variável do token, URL da API, timeouts, tamanho de mídia |
| `sources` | Lista de `{name, factory, enabled, settings}` |

O **perfil** é importado uma vez como nota-base e contribui com termos para o BM25. **Aliases** são
bidirecionais: `placa_video: ["gpu", "graphics card", "geforce", "radeon"]` faz um anúncio com
qualquer desses termos combinar com a menção de qualquer outro. **Regras** rodam depois do spam em
ordem crescente de `priority`; cada uma tem `id`, ação `allow` ou `deny` e frases `any` ou grupos
`all`. A primeira regra que casar vence, então exceções estreitas podem vir antes de bloqueios
amplos. A comparação ignora acentos e trabalha com palavras inteiras.

No primeiro início de um banco, perfil, aliases e regras do YAML viram a revisão zero. Eles nunca
são reimportados; depois disso o SQLite é autoritativo, e apagar o banco de preferências é o único
reseed automático.

## Orçamento do Gemini

As tentativas ao Gemini são serializadas e registradas antes de cada requisição HTTP. Por padrão,
um dia de cota do Pacífico permite 400 tentativas, com no máximo 350 avaliações, 25 chamadas de
preferências e 25 pesquisas, e cinco requisições por minuto móvel. Quando o orçamento do dia acaba,
as chamadas falham localmente até a próxima meia-noite do Pacífico sem aumentar a fila de retry; os
cartões voltam ao formato simples.

## Filtragem determinística de promoções

Para manter o Gemini nas preferências, mas não para julgar promoções:

```yaml
pipeline:
  gemini_evaluation_enabled: false
  bm25_threshold: 2.0
  bm25_auto_forward_threshold: 7.0  # Ajuste para suas fontes e seu perfil
  bm25_auto_forward_mode: live      # Use shadow enquanto valida o limiar
```

Sem avaliação, promoções incertas são descartadas em vez de irem ao Gemini. Só ofertas
excepcionais comprovadas e candidatos acima do limiar superior que passam por todos os gates em
modo `live` são entregues. O BM25 não tem escala universal, então junte evidências de replay e
shadow antes de usar `live`.

## Atualização da configuração em camadas

Faça backup do banco e mantenha seu arquivo atual como configuração completa:

```bash
mv config/config.local.yaml config/config.yaml
```

Remova qualquer linha `extends` e compare o resultado com o `config/config.yaml` rastreado. Modos
antigos de runtime/fonte, chaves de proprietário/chat e destinos de chat no sink falham na
validação com mensagem clara e precisam ser removidos.
