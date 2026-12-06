[README](../../README.pt-BR.md) · [Uso](usage.md) · [Fontes](sources.md) · [Configuração](configuration.md) · [Arquitetura](architecture.md) · [Operação](operations.md) · [Desenvolvimento](development.md) · [English](../usage.md)

# Uso do bot

## Membros

Cada membro tem um UUIDv4 imutável; nomes do Telegram e números de telefone nunca são usados como
identidade. O administrador (`TELEGRAM_ADMIN_USER_ID`) cria convites com `/invite`. O membro resgata
o token de uso único com `/start <token>` numa conversa privada, vê só o próprio estado e consulta
seu UUID com `/account`. Só um administrador ativo pode convidar, listar, desativar ou reativar
membros.

## Preferências

Escreva naturalmente: produtos, preço máximo, atributos obrigatórios ou excluídos, aliases e
categorias que não quer ver. O Gemini transforma a mensagem numa proposta de mudança, e o código
sempre mostra na resposta as preferências salvas. Mudanças pequenas valem na hora. Edição de
regras, exclusão em massa ou por categoria, mudanças em mais de cinco entradas, restaurações por
data e `undo` de várias entradas exigem o botão **Confirmar** ligado ao ID; os botões expiram em
dez minutos e um "sim" isolado nunca confirma.

Cada mudança cria uma revisão auditada; desfazer e restaurar criam novas revisões, então o
histórico aplicado nunca é apagado. Uma promoção em andamento mantém o snapshot com que começou; a
próxima já vê a mudança.

Cada interesse guarda `search_terms`: expressões alternativas de busca, não palavras que precisam
aparecer todas. Mantenha cada uma curta e específica (um modelo, produto ou marca com produto). A
comparação ignora maiúsculas, acentos, conectivos, ordem das palavras e espaço entre letras e
números, mas exige todos os termos relevantes da alternativa escolhida.

| Comando | Resultado |
| --- | --- |
| `/start`, `/help` | Apresentação, exemplos e ajuda |
| `/preferences` | Preferências salvas |
| `/history` | Revisões recentes |
| `/preview <instrução>` | Interpreta e valida sem salvar |
| `/undo` | Desfaz a última mudança com uma nova revisão |
| `/confirm <id>`, `/cancel <id>` | Resolve exatamente uma solicitação pendente |
| `/language` | Inglês ou português brasileiro |
| `/account` | Mostra seu UUID de membro |

Cumprimentos, pedidos de ajuda, pedidos simples de exibição e comandos desconhecidos são
respondidos sem Gemini. Mudanças que usam Gemini são limitadas a cinco por minuto e vinte por hora,
com estado persistido entre reinícios; prévias contam, consultas e confirmações não. Os menus
editam um único painel, enquanto pedidos digitados, promoções e alertas criam mensagens novas.

## Idioma

O idioma do perfil do Telegram é usado como sugestão na primeira mensagem; depois a escolha fica
salva e pode ser trocada com `/language`. A interface, os motivos e a pesquisa saem em inglês ou
português brasileiro. Os textos fixos ficam em `promo_bot/locales/*.yaml`, que a inicialização
valida (chaves, placeholders e plurais). O Gemini escreve direto no idioma de quem recebe.

## Ofertas excepcionais

Ofertas excepcionais (erro de preço comprovado, menor preço histórico, desconto acima de 50% ou
temperatura da comunidade de `pipeline.exceptional_temperature` ou mais) ficam **desligadas por
padrão** para cada usuário. Cada um pode ativá-las no menu **Configurações de ofertas**; a escolha
salva persiste após atualizações e reinícios. Desligadas, essas ofertas passam pela filtragem
normal de interesses. Um usuário sem interesses não recebe nada até ativá-las.

## Como fica um cartão entregue

Posts de origem são bagunçados, então o texto deles nunca é copiado. Com
`gemini.presentation_enabled` (ligado por padrão), o Gemini extrai os dados da oferta com evidência
do post, um segundo pedido os verifica e um terceiro os traduz quando o post está em outro idioma; o código monta o cartão. A extração
fica em cache por post e a tradução por idioma, então uma oferta custa no máximo três pedidos, não
importa quantos usuários a recebam. Cada evidência citada precisa aparecer no post, ignorando
maiúsculas, acentos, pontuação e espaços; um dado opcional (preço, loja, cupom, destaque…) sem
evidência sai do cartão, e só a falta do nome do produto leva ao cartão simples. Este post:

```text
Tênis Nike Court Lite 4 (38 a 44)
De R$ 589 por R$ 308
Use o Cupom: PRAMODA
Loja Oficial Nike no ML
menor preço histórico
```

vira este cartão para um usuário em português:

```text
Tênis Nike Court Lite 4                    (negrito)
Tamanhos 38 a 44

R$ 308,00   R$ 589,00                      (negrito, riscado)
48% OFF · Menor preço histórico

Cupom                                      (negrito)
PRAMODA                                    (código)
Aplique no carrinho

Loja: Loja Oficial Nike no ML              (itálico)

Por que combinou                           (negrito)
▎Combina com seu interesse em tênis Nike; R$ 308 está abaixo do seu teto de R$ 400.
[Ver oferta]
```

Se a apresentação estiver desligada, o orçamento acabar ou uma checagem falhar, o cartão mostra
título, preço, os códigos de cupom das linhas que falam em cupom e o motivo. A formatação usa
entidades UTF-16 explícitas (`bold`, `italic`, `strikethrough`, `code`, `blockquote`,
`expandable_blockquote`, `text_link`) em vez de parse mode, então marcações da fonte continuam
literais e o Gemini nunca escreve links. Botões só vêm de URLs HTTP(S) capturadas. Os cartões não
têm emoji e nunca mostram nome da fonte, motivos internos ou metadados do Gemini.

Imagens só são baixadas depois da aceitação, nunca vão ao Gemini, são validadas, limitadas a 10 MB,
guardadas em `/state/media` e apagadas quando todas as entregas terminam. O cartão vai como foto
quando cabe na legenda de 1.024 caracteres do Telegram; senão, como texto. Se a imagem ou a
formatação falhar, vai um cartão em texto simples.

## Pesquisa do produto

Com `gemini.research_enabled`, cada oferta entregue traz um relatório na mesma mensagem: um
veredito em negrito de uma frase, dois a quatro parágrafos (até 1.500 caracteres, recolhidos até
tocar) sobre qualidade e confiabilidade segundo análises e donos, reclamações comuns e preços
recentes, e depois as fontes usadas e as Search Suggestions do Google. Um cartão com pesquisa vai
como texto, com a imagem pública da oferta como prévia grande de link; fotos do Telegram sem URL
pública ficam de fora nesse caso.

O relatório só aparece quando a resposta do Gemini se apoia em pelo menos uma fonte e traz Search
Suggestions. A pesquisa só roda depois da aceitação, fica em cache por usuário, produto e preço e é
limitada a `gemini.research_cap` pedidos por dia do Pacífico, contados dentro de
`gemini.daily_cap`.

`gemini.research_sources` define onde procurar. Cada tópico tem nome, uma descrição que o Gemini
usa para escolhê-lo e domínios preferidos (tecnologia usa por padrão Reddit, Linus Tech Tips, Gamers
Nexus, RTINGS, Notebookcheck, TechPowerUp e Adrenaline). Domínios `price_only` (Zoom e Buscapé)
servem para conferir preço, nunca para julgar qualidade, e `avoid` lista domínios que não devem ser
usados. A API do Gemini não consegue limitar o Google Search a sites, então as preferências são
instruções no prompt; domínios evitados também são removidos no código das fontes exibidas.

Os termos do Google para resultados com busca exigem mostrar as Search Suggestions junto, sem
modificação, só para o usuário que recebeu o resultado, e restringem cache. O Telegram não exibe o
widget do Google, então o Sieve mostra cada sugestão como link para a mesma página de busca, nunca
reaproveita um relatório para outro usuário e nunca o edita. Os termos não tratam de apps de chat,
então isso é uma adaptação de boa-fé, não uma garantia; deixe a pesquisa desligada se isso não for
aceitável para você.

Nos modelos Gemini 3 em diante, o Google cobra cada consulta de busca feita pelo modelo: 5.000 por
mês são grátis, depois US$ 14 a cada mil, com limite de 1.500 por dia (conferido em 2026-12-03). Um
relatório pode fazer várias consultas.

## Ofertas esfriando

Para fontes que informam temperatura da comunidade (Pelando), o Sieve acompanha cada cartão
entregue durante `cooling_window_seconds` (600 por padrão). Se a temperatura ficar negativa, a
mensagem é apagada. Se cair abaixo do valor no envio, o cartão ganha a nota "Esfriando" no topo,
que some se a oferta se recuperar. A notificação no celular já terá tocado. O acompanhamento para
após reiniciar ou quando a oferta sai da primeira página da fonte; use 0 para desligar.
