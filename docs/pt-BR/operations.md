[README](../../README.pt-BR.md) · [Uso](usage.md) · [Fontes](sources.md) · [Configuração](configuration.md) · [Arquitetura](architecture.md) · [Operação](operations.md) · [Desenvolvimento](development.md) · [English](../operations.md)

# Operação

## CLI

O comando `sieve` recebe `--config` e `--log-level` globais e depois um subcomando.

| Comando | Função |
| --- | --- |
| `run` | Inicia o serviço. |
| `auth-telegram [--source NOME]` | Cria ou renova a sessão Telethon de uma fonte com login por QR code. |
| `smoke-telegram-preferences [--source NOME] [--session-path CAMINHO] [--timeout SEGUNDOS]` | Verificação ao vivo, sem mutação, do bot de preferências com uma sessão dedicada. |
| `replay FIXTURE [--no-fail]` | Mede a filtragem anterior ao LLM com um arquivo JSONL rotulado. |
| `health` | Imprime a saúde em JSON; sai com 1 se não estiver saudável. Usado pelo healthcheck do Docker. |
| `validate-config [--runtime]` | Valida as configurações; `--runtime` também verifica variáveis obrigatórias e factories, sem chamadas de API. |

## Saúde e depuração

O Docker roda `health` a cada 60 segundos: ele verifica `PRAGMA quick_check` e um heartbeat com
menos de 180 segundos. Use `docker compose ps`, `docker compose exec sieve health` e
`docker compose logs --since 10m sieve`; para mais detalhes, defina `SIEVE_LOG_LEVEL=DEBUG` e recrie
o contêiner. Os logs JSON trazem componente, tipo da exceção, status do provedor, falhas
consecutivas, tempo até nova tentativa e decisão de alerta, nunca corpos de mensagens, contatos,
tokens, usernames ou nomes de exibição.

O encerramento dá 30 segundos para processar a fila (o Docker espera 60); o log
`shutdown_queue_timeout` indica processamento incompleto. Entradas do outbox e de retry sobrevivem
a reinícios.

## Deploy

`auto-deploy.sh` usa o diretório do próprio repositório e o contexto atual do Docker; um agendador
pode substituí-los com `SIEVE_REPO_DIR` e `SIEVE_DOCKER_CONTEXT`, e `SIEVE_OTHER_DOCKER_CONTEXT`
verifica se há um bot duplicado em outro contexto. São variáveis do agendador, não do contêiner. O
script valida a configuração antes de recriar o serviço e recusa alterações em arquivos
rastreados. O polling do Telegram se recusa a iniciar se o bot tiver webhook e nunca o remove.

## Checklist pré-live

A entrega de promoções é sempre ao vivo e com som; só o autoencaminhamento do BM25 tem modo
`off`/`shadow`/`live`, e `shadow` registra candidatos sem entregá-los.

- [ ] Rode a suíte completa, incluindo o gate Docker: `SIEVE_RUN_SYSTEM=1 python -m pytest -m system`
- [ ] Mantenha o autoencaminhamento BM25 em `shadow` até a evidência ser aceitável
- [ ] Revise as métricas de replay; ajuste perfil, aliases, regras e o limiar do BM25
- [ ] Com o bot rodando, execute o gate ao vivo:
      `docker compose run --rm sieve --config /app/config/config.yaml smoke-telegram-preferences --source telegram-principal`
- [ ] Mude só o autoencaminhamento BM25 para `live`

Não avance sem: nenhuma entrega duplicada, nenhum crescimento contínuo de memória, recuperação
limpa após reinícios e as metas de replay de 90% de rejeição e 95% de retenção.

O gate ao vivo descobre o bot pelo token, confirma que a conta Telethon dedicada é a dona das
preferências, envia `/preferences`, faz um `/preview` com nonce e comprova que o estado salvo não
mudou. A sessão padrão é `/state/telegram-smoke-user`; nunca aponte `--session-path` para a sessão
de uma fonte. Ele imprime um relatório JSON curto e falha em timeouts, conflitos de identidade ou
webhook, prévias ambíguas ou estado alterado. `--timeout` usa 90 segundos por padrão (10–300).

## Calibração por replay

O replay mede as etapas anteriores ao LLM com dados rotulados: a ideia é não pagar o Gemini por lixo
óbvio nem perder em silêncio ofertas que você queria. Cada linha JSONL é um `Promotion.to_dict()`
com um booleano `relevant`, direto ou dentro de uma chave `promotion`; veja
[`fixtures/labeled.example.jsonl`](../../fixtures/labeled.example.jsonl).

```bash
sieve --config config/config.yaml replay fixtures/labeled.example.jsonl
```

O comando falha a menos que a filtragem **rejeite ≥90% das ofertas irrelevantes** e **mantenha ≥95%
das relevantes**; `--no-fail` só imprime as métricas. O replay usa um corpus offline já aquecido,
enquanto o pipeline ao vivo manda os primeiros 500 documentos do corpus ao Gemini, então o começo ao
vivo é mais permissivo. A fixture de duas linhas só documenta o formato.
