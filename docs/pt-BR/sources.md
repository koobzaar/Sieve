[README](../../README.pt-BR.md) · [Uso](usage.md) · [Fontes](sources.md) · [Configuração](configuration.md) · [Arquitetura](architecture.md) · [Operação](operations.md) · [Desenvolvimento](development.md) · [English](../sources.md)

# Fontes de promoções

Fontes são plugins. Cada entrada em `sources` indica um caminho `module:factory`, e o núcleo nunca
se refere a uma fonte específica. As duas fontes incluídas vêm desligadas na configuração
rastreada; pelo menos uma precisa estar ativa antes de `run`.

| Fonte | Factory | Cobertura | Precisa de |
| --- | --- | --- | --- |
| Grupos/canais do Telegram | `promo_bot.sources.telegram:create_telegram_source` | Qualquer grupo ou canal visível para sua conta de usuário | Credenciais do Telethon e sessão logada |
| [Pelando `/recentes`](https://www.pelando.com.br/recentes) | `promo_bot.sources.pelando:create_pelando_source` | Site de promoções voltado ao Brasil | Nada; intervalo, timeout e user agent são opcionais |

```yaml
sources:
  - name: telegram-principal
    factory: promo_bot.sources.telegram:create_telegram_source
    enabled: true
    settings:
      chat_ids: [-1001234567890]

  - name: pelando
    factory: promo_bot.sources.pelando:create_pelando_source
    enabled: false
```

## Telegram

Os `chat_ids` são importados como grupos ativos só na primeira vez em que a fonte aparece num banco
novo; podem ficar vazios. Depois disso o SQLite é autoritativo: os grupos são escolhidos no menu
**Grupos**, exclusivo do administrador, e a escolha persiste entre reinícios e mudanças no YAML. A
conta atualiza nesse menu os grupos e canais que enxerga; os novos ficam desativados até serem
selecionados. Com zero grupos ativos a conta continua conectada para descoberta, mas não emite nada.

## Pelando

As ofertas são avaliadas assim que aparecem e não são reemitidas a cada consulta. Se uma oferta
avaliada atingir `pipeline.exceptional_temperature` depois, enquanto ainda estiver no feed, ela é
reavaliada uma vez, só para quem ativou ofertas excepcionais, e nunca é reenviada a quem já a
recebeu. `settle_seconds` (padrão 0) pode segurar ofertas novas para a temperatura se formar;
ofertas que já chegam quentes não esperam. O estado de observação fica em memória, limitado por
`watch_limit` e `watch_ttl_seconds`; após reiniciar, ofertas ainda no feed não são reenviadas.
Mudanças de temperatura dentro de `cooling_window_seconds` após uma entrega acionam as
[ofertas esfriando](usage.md#ofertas-esfriando).

## Adicionar uma fonte

Uma fonte é um módulo com uma factory que devolve um objeto que implementa `PromotionSource`
(`promo_bot/protocols.py`):

```python
from promo_bot.config import ConfigurationError, env_secret
from promo_bot.models import Promotion
from promo_bot.protocols import HealthReporter, SourceSchemaError


def validate_settings(name: str, settings: dict) -> None:
    """Opcional. Checagens estáticas, rodadas por validate-config e na inicialização."""
    if "feed_url" not in settings:
        raise ConfigurationError(f"source {name}.feed_url is required")


def validate_runtime(name: str, settings: dict) -> None:
    """Opcional. Checagens de ambiente, rodadas por validate-config --runtime."""
    env_secret(settings.get("token_env", "MY_SOURCE_TOKEN"))


class MySource:
    def __init__(self, settings, name, http_client, health_reporter: HealthReporter):
        self.name = name
        ...

    async def run(self, emit, stop) -> None:
        while not stop.is_set():
            ...  # buscar; levantar SourceSchemaError se o formato da página mudou
            await emit(Promotion(id=native_id, source=self.name, title=title, url=url))
            await self.health_reporter(self.name, None)

    async def close(self) -> None: ...


def create_my_source(settings, *, name, http_client, health_reporter) -> MySource:
    return MySource(settings, name, http_client, health_reporter)
```

- A factory recebe `settings` e os argumentos nomeados que declarar: `name`, `http_client`
  (`httpx.AsyncClient` compartilhado), `health_reporter`, `state_store` e `exceptional_temperature`.
- `validate_settings` e `validate_runtime` são opcionais e levantam `ConfigurationError`. Nunca
  coloque segredos nas settings; referencie variáveis de ambiente com chaves `*_env`.
- Levante `SourceSchemaError` quando o formato da fonte mudar: a falha vai para os logs e para a
  saúde sem alertas no Telegram. Informe outras falhas pelo `health_reporter`.
- Não reemita itens inalterados. Preencha `Promotion.temperature` se a fonte tiver votos da
  comunidade; a regra de oferta excepcional e o esfriamento usam o valor sem conhecer a fonte.
- Mídia é um `MediaReference(kind="url", url=...)`, resolvido só depois da aceitação.
- Adicione testes determinísticos com fixtures salvas em `tests/`, como faz `tests/test_sources.py`.
