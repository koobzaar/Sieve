[README](../../README.pt-BR.md) · [Uso](usage.md) · [Fontes](sources.md) · [Configuração](configuration.md) · [Arquitetura](architecture.md) · [Operação](operations.md) · [Desenvolvimento](development.md) · [English](../architecture.md)

# Como funciona

```mermaid
flowchart TD
    SRC[Plugins de fonte<br/><i>Telegram, Pelando, ...</i>] --> Q[Fila asyncio limitada<br/>capacidade 256]

    Q --> PS[Snapshot atômico das preferências]
    PS --> HF{Spam, exclusão ou regra}
    HF -->|spam fixo, exclusão explícita,<br/>regra deny prioritária| X1[descartar]
    HF --> DD{Já vista ou entregue?}
    DD -->|id nativo, hash do conteúdo,<br/>não mais barata| X2[descartar]

    DD --> PC{Viola uma restrição?}
    PC -->|preço ou atributo comprovadamente fora| X5[descartar]
    PC --> EX{Excepcional?}
    EX -->|erro de preço, menor histórico,<br/>desconto &gt;50% ou temperatura &ge; 300| DEL[Entregar]
    EX -->|atributos obrigatórios desconhecidos| LLM
    EX -->|não| READY{BM25 pronto?}
    READY -->|corpus frio ou rebuild de aliases| LLM
    READY -->|sim| BM{Faixa do score}
    BM -->|score &lt; 2| AUDIT{Amostra de 5%?}
    AUDIT -->|não| X3[descartar]
    AUDIT -->|sim| ALLM[Auditoria Gemini]
    ALLM -->|registrar rótulo, nunca entregar| X3
    BM -->|2 &le; score &lt; 7| INT{Interesse concreto?}
    BM -->|score &ge; 7| GATE{Gates determinísticos?}
    GATE -->|não| INT
    GATE -->|sim + BM25 shadow| CAND[Marcar candidato]
    CAND --> INT
    GATE -->|sim + modo live validado| DEL
    INT -->|não| X4[descartar]
    INT -->|sim| LLM[Decisão estruturada do Gemini]

    LLM -->|forward| DEL
    LLM -->|discard| X4
    LLM -->|erro transitório| RQ[Fila de retry<br/>100 itens / 1 h]
    RQ --> LLM

    DEL --> OBOX[Outbox persistente por usuário]
    OBOX --> CARD[Cartão com dados verificados<br/>+ pesquisa opcional]
    CARD --> OUT[sendPhoto ou sendMessage]
    OUT -.->|temperatura cai| COOL[Marcar esfriando ou apagar]
```

## Etapas

| Etapa | Comportamento |
| --- | --- |
| **Spam, exclusões, regras** | Primeiro o spam fixo, depois as exclusões explícitas do usuário, depois as regras `allow`/`deny` em ordem, em que a primeira que casar vence. |
| **Deduplicação** | Proteção contra replay nativo por fonte e impressões digitais de URL/produto por usuário entre fontes por 10 minutos. Ofertas entregues ficam lembradas por usuário durante `state.delivery_dedup_seconds`; um repost só é anunciado de novo se estiver mais barato. Checado antes de qualquer chamada ao Gemini. |
| **Restrições** | Violações comprovadas de preço ou atributo são descartadas antes do bypass excepcional. Atributos obrigatórios desconhecidos ficam indecididos. |
| **Bypass excepcional** | Pula BM25 e LLM para quem ativou a opção. Se um atributo obrigatório não puder ser comprovado, a promoção vai ao Gemini. |
| **BM25** | Okapi BM25 ponderado (`k1=1,2`, `b=0,75`) com limiares `2,0` e `7,0`. Falha aberto para o Gemini com corpus frio e durante rebuild de aliases. |
| **Admissão por interesse** | O Gemini só é chamado depois de um match com interesse estruturado (considerando aliases), com no máximo cinco interesses num contexto de 2.500 caracteres. |
| **Avaliação Gemini** | Decisão estruturada opcional com motivo escrito no idioma do usuário; pedidos serializados, orçamentos persistidos e no máximo duas tentativas para falhas de transporte/5xx. Um 429 nunca é repetido imediatamente. |
| **Entrega** | Outbox persistente por usuário com recuperação após reinício, retries limitados, falhas permanentes visíveis e fallback em texto simples. A entrega é pelo menos uma vez: um timeout ambíguo pode raramente duplicar uma mensagem em vez de perdê-la. |

## Propriedades de projeto

- **Tudo plugável.** Fontes, avaliador e sink vêm de caminhos `module:factory` no YAML e seguem os
  protocolos de `promo_bot/protocols.py`. Cada fonte valida as próprias configurações.
- **Tudo limitado.** Fila de entrada 256, fila e outbox de preferências 20, fila de retry 100 itens
  / 1 hora, corpus de 10.000 documentos, estado de preferências 500 entradas / 128 KB, limpeza
  incremental.
- **Preferências revisionadas ao vivo.** O SQLite é autoritativo, toda mudança é auditada e cada
  promoção usa um snapshot imutável. Mudanças de aliases reconstroem o índice em gerações de 250
  documentos e trocam de forma atômica.
- **Contêiner fechado.** Sem root, sistema de arquivos raiz somente leitura, capacidades removidas,
  `no-new-privileges`, 64 PIDs, tmpfs de 16 MB, logs 10 MB × 3.
- **Observável.** Logs JSON no stdout; alertas no Telegram para falhas de transporte das fontes,
  erros de banco, indisponibilidade do LLM e pressão de memória. Mudanças de formato de uma fonte
  (`SourceSchemaError`) vão para os logs e para a saúde, sem alertas.

## A matemática

Para cada termo `t` da consulta e documento de promoção `d`, o Sieve usa Okapi BM25 ponderado:

```text
score(q, d) = Σ IDF(t) · [ f(t,d) · (k₁ + 1) ]
                         ───────────────────────── · w(t)
                         f(t,d) + k₁ · (1 - b + b · |d| / avgdl)

IDF(t) = ln(1 + (N - df(t) + 0,5) / (df(t) + 0,5))
```

`f(t,d)` é a frequência do termo, `|d|` o tamanho da promoção, `avgdl` o tamanho médio no corpus,
`N` o total de documentos e `df(t)` quantos documentos contêm o termo. Um termo raro, como um modelo
específico, informa mais do que uma palavra comum como "oferta". A importância `I` de um interesse
vira um multiplicador linear:

```text
w(I) = 0,5 + I / 100,     0 ≤ I ≤ 100       (0 → 0,5×, 50 → 1,0×, 100 → 1,5×)
```

Aliases expandem os termos indexados sem alterar o texto salvo. O contexto informa o Gemini, mas
não aumenta a relevância no BM25.

### Por que os limiares são 2 e 7

BM25 não é porcentagem nem probabilidade; a escala muda com `N`, `df(t)`, tamanho, aliases e pesos.
Numa promoção de tamanho médio com o termo uma vez, a fração de saturação vale exatamente `1`, então
o termo contribui cerca de `IDF(t) · w(t)`. No primeiro corpus estável, `N = 500`:

| Frequência no corpus | `IDF(t)` | Contribuição com peso `1,0` |
| ---: | ---: | ---: |
| `df = 1` | `5,81` | `≈ 5,81` |
| `df = 10` | `3,87` | `≈ 3,87` |
| `df = 50` | `2,29` | `≈ 2,29` |

`2,0` elimina matches lexicais fracos; `7,0` marca uma faixa forte. Isso não prova relevância: um
único termo raríssimo com peso máximo chega a `5,81 × 1,5 ≈ 8,72` sozinho. O candidato também
precisa casar literalmente com um termo de um interesse estruturado, ter todas as restrições
comprovadas e não parecer acessório do produto principal. Aliases ajudam o BM25, mas não satisfazem
sozinhos esse gate literal.

```text
score < 2,0       → descartar; 5% vão para auditoria Gemini sem possibilidade de entrega
2,0 ≤ score < 7,0 → Gemini decide
score ≥ 7,0       → aplicar gates; em shadow, marcar candidato e ainda deixar o Gemini decidir
BM25 indisponível → Gemini decide
```

`7,0` é um ponto inicial experimental. Só considere `live` depois de pelo menos 300 candidatos
shadow elegíveis sem falso encaminhamento confirmado: com zero falhas em `n` observações, a regra
dos três limita o risco de 95% a cerca de `3/n`, ou `1%` quando `n = 300`.

Preço e atributos têm três resultados: `satisfeito`, `violado` ou `desconhecido`. Uma violação é
descartada antes do bypass excepcional, um match mantém o bypass, e um atributo obrigatório
desconhecido numa oferta excepcional possivelmente relevante vai ao Gemini, para que a falta de
informação nunca vire evidência.
