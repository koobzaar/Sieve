<p align="right">
  <a href="README.pt-BR.md"><img src="https://img.shields.io/badge/PT--BR-Português-009C3B?style=flat-square" alt="Português (Brasil)" /></a>
  <a href="README.md"><img src="https://img.shields.io/badge/EN-English-6C757D?style=flat-square" alt="English" /></a>
</p>

<div align="center">

# Sieve

**Rastreador de promoções com fontes plugáveis, preferências em linguagem natural, filtragem BM25 e apresentação pelo Gemini resistente a envenenamento.**

<p>
  <a href="#instalação-rápida">Instalação rápida</a> •
  <a href="docs/pt-BR/usage.md">Uso</a> •
  <a href="docs/pt-BR/sources.md">Fontes</a> •
  <a href="docs/pt-BR/configuration.md">Configuração</a> •
  <a href="docs/pt-BR/architecture.md">Como funciona</a> •
  <a href="docs/pt-BR/operations.md">Operação</a>
</p>

<p>
  <img src="https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white" alt="Python 3.12+" />
  <img src="https://img.shields.io/badge/runtime-asyncio-1f6feb" alt="asyncio" />
  <img src="https://img.shields.io/badge/deploy-Docker%20Compose-2496ED?logo=docker&logoColor=white" alt="Docker Compose" />
  <img src="https://img.shields.io/badge/target-Raspberry%20Pi%204B%202GB-C51A4A?logo=raspberrypi&logoColor=white" alt="Raspberry Pi 4B" />
  <img src="https://img.shields.io/github/stars/koobzaar/Sieve?style=flat" alt="Stars" />
</p>

<img src="assets/sieve_telegram_br.gif" alt="Demonstração do bot Sieve no Telegram" width="100%" />

</div>

---

> [!WARNING]
> **O Sieve está em beta e novas versões podem quebrar implantações existentes.** Fixe uma versão
> conhecida e não atualize um bot saudável sem revisar o [CHANGELOG.md](CHANGELOG.md). Faça backup
> do SQLite antes de atualizar. Para fazer downgrade, restaure o backup anterior à migração. O
> Sieve nunca exige nem armazena números de telefone.

## Visão geral

O Sieve acompanha fontes de promoções, compara cada promoção com as preferências privadas de cada
membro e envia as que combinam para a conversa privada desse membro no Telegram. Para acompanhar
algo, basta mandar uma mensagem ao bot, sem sintaxe especial nem editar configuração:

```text
Acompanhe o fone Sony WH-1000XM5 até R$ 1.800
Quero monitores OLED com pelo menos 144 Hz
Considere "placa de vídeo" e "GPU" a mesma coisa
Não quero promoções de perfumes
```

O objetivo é controlar custo e ruído. A maioria das promoções nunca chega ao Gemini: verificações
de spam e regras prioritárias rejeitam categorias indesejadas, a deduplicação descarta reposts, o
BM25 descarta correspondências fracas e um filtro de interesses com aliases descarta candidatos
amplos. Só correspondências concretas vão para o avaliador.

O Sieve foi feito para rodar continuamente em um Raspberry Pi 4B (2 GB): processo único, filas
limitadas, limite de 256 MB no contêiner, um limite interno de 220 MB que reinicia antes do OOM
killer e um banco SQLite WAL que se limpa sozinho.

---

## Instalação rápida

### Requisitos

- Docker com Docker Compose (ou Python 3.12+ para rodar localmente).
- Um **bot** do Telegram (criado pelo BotFather) com uma conversa privada já aberta com sua conta.
  Ele entrega as promoções e recebe os comandos de preferência.
- Uma chave da API Gemini. A pesquisa de produto com Google Search exige uma chave **paga**.
- Só para ler grupos do Telegram: uma **conta de usuário** com
  [credenciais de API](https://my.telegram.org). O Sieve faz o login dela por QR code.

### 1. Configurar segredos

```bash
git clone https://github.com/koobzaar/Sieve.git
cd Sieve
cp .env.example .env
```

No PowerShell, use `Copy-Item .env.example .env`. Preencha `GEMINI_API_KEY`, `TELEGRAM_BOT_TOKEN` e
`TELEGRAM_ADMIN_USER_ID` em `.env`. O exemplo ativa o Pelando e o bot de preferências. Ler grupos
do Telegram é opcional e também exige `TELEGRAM_API_ID`, `TELEGRAM_API_HASH` e o login abaixo. As
outras opções comuns estão em [Variáveis de ambiente](docs/pt-BR/configuration.md#variáveis-de-ambiente).

> [!WARNING]
> Mantenha `.env`, arquivos de sessão do Telegram e o estado SQLite privados. O
> `config/config.yaml` rastreado não contém segredos; ele só nomeia as variáveis que os guardam.

### 2. Login da conta de usuário do Telegram (opcional)

Pule esta etapa se usar apenas o Pelando. Caso contrário, construa a imagem e faça o login uma vez;
o Telethon grava a sessão no volume persistente `/state`.

```bash
docker compose build sieve
docker compose run --rm sieve \
  --config /app/config/config.yaml auth-telegram --source telegram-principal
```

Escaneie o QR code em **Telegram → Configurações → Dispositivos → Conectar Desktop**. Só a senha de
2FA pode ser pedida. Depois defina `SIEVE_TELEGRAM_ENABLED=true` em `.env`.

### 3. Validar e iniciar

```bash
docker compose config --quiet
docker compose build sieve
docker compose run --rm sieve validate-config --runtime
docker compose up -d --wait
docker compose logs -f sieve
```

Envie `/start` ao bot e descreva os produtos que deseja acompanhar. Depois de mudar `.env` ou o
YAML, execute `docker compose up -d --force-recreate --wait`; não é preciso reconstruir a imagem.

<details>
<summary><b>Rodar sem Docker</b></summary>

```bash
python -m venv .venv
.venv/bin/pip install -e .
.venv/bin/sieve --config config/config.yaml run
```

Exporte antes as variáveis de `.env` no shell: o Python não lê arquivos dotenv. Aponte
`state.path`, `state.media_path` e `session_path` para pastas locais graváveis em vez de `/state`.
No Windows, use `.venv\Scripts\`. `SIEVE_CONFIG` e `SIEVE_LOG_LEVEL` definem os padrões da CLI; as
flags `--config` e `--log-level` têm prioridade.

</details>

## O que você recebe

- **Preferências em linguagem natural** numa conversa privada do Telegram, por membro, com
  revisões, desfazer e confirmação para mudanças arriscadas. Em inglês e português brasileiro.
- **Filtragem barata.** Spam, regras, deduplicação, BM25 e filtro de interesses rodam antes de
  qualquer chamada ao Gemini; uma oferta que você já recebeu não é anunciada de novo, a menos que
  fique mais barata.
- **Cartões limpos.** O Gemini extrai e verifica os dados da oferta e o código monta o cartão; o
  texto bruto do post nunca é copiado. Uma pesquisa opcional com fontes diz se o produto vale a
  pena, na mesma mensagem.
- **Ofertas excepcionais** (erro de preço, menor preço histórico, grandes descontos, ofertas muito
  votadas), desligadas por padrão e ativadas por usuário.
- **Esfriando.** Uma oferta do Pelando entregue cuja temperatura fica negativa em até 10 minutos é
  apagada; uma que esfria ganha uma marcação.
- **Fontes plugáveis.** Grupos do Telegram e Pelando vêm incluídos; outro site é um módulo com uma
  factory, veja [Adicionar uma fonte](docs/pt-BR/sources.md#adicionar-uma-fonte).

## Documentação

| Guia | Conteúdo |
| --- | --- |
| [Uso](docs/pt-BR/usage.md) | Membros, preferências, comandos, ofertas excepcionais, cartões, pesquisa, esfriamento |
| [Fontes](docs/pt-BR/sources.md) | Comportamento do Telegram e do Pelando e como adicionar uma fonte |
| [Configuração](docs/pt-BR/configuration.md) | Variáveis de ambiente, seções do YAML, orçamento do Gemini, modo determinístico |
| [Arquitetura](docs/pt-BR/architecture.md) | Diagrama do pipeline, etapas, propriedades de projeto, matemática do BM25 |
| [Operação](docs/pt-BR/operations.md) | CLI, saúde e depuração, deploy, checklist pré-live, replay |
| [Desenvolvimento](docs/pt-BR/development.md) | Testes, dependências, estrutura do projeto |

As mudanças estão no [CHANGELOG.md](CHANGELOG.md); as regras para contribuir, no [AGENTS.md](AGENTS.md).

---

## Créditos

O ciclo de vida do Telethon segue a [documentação estável do Telethon](https://docs.telethon.dev/en/stable/).
A leitura do feed estruturado do Pelando segue o precedente de [ffirenn/pelando_bot](https://github.com/ffirenn/pelando_bot).

## Licença

Disponível sob a [Licença MIT](LICENSE).
