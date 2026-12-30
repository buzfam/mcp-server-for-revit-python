# Eval de escolha de tools

Mede, com pedidos reais de escritório (`tool_selection_cases.json`), se o modelo
escolhe a tool certa e monta argumentos válidos. As tools e os schemas vêm do
servidor ao vivo (`main.mcp.list_tools()`), então a mesma bateria roda antes e
depois de uma reorganização: só o arquivo de casos precisa acompanhar nomes novos.

Nada aqui chama o Revit. No backend `claude-cli`, um servidor MCP falso expõe as
mesmas definições e só registra a chamada.

## Sem chave: conferir os casos

```bash
uv run --frozen python scripts/eval_tool_selection.py --check-cases
```

Confere que cada `expected_tool` existe e que cada chave de `expected_args`
existe no `inputSchema` da tool. Sai com código 1 se algo não bater. O mesmo
teste roda no pytest (`tests/unit/test_eval_cases.py`).

## Com o modelo

Duas formas:

```bash
# 1) Claude Code em modo headless, com a assinatura já logada (sem chave)
uv run --frozen python scripts/eval_tool_selection.py --backend claude-cli --out evals/runs/antes.json

# 2) Messages API (precisa de credencial)
ant auth login   # ou defina ANTHROPIC_API_KEY. ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
ANTHROPIC_AUTH_TOKEN=$(ant auth print-credentials --access-token) \
  uv run --frozen python scripts/eval_tool_selection.py --backend api --out evals/runs/antes.json
```

Opções: `--model` (padrão `claude-opus-5-6`; exige retenção de 30 dias, em ZDR
use `claude-opus-5-5`), `--effort` (só `api`, padrão `medium`), `--repeat N`,
`--only id1,id2`, `--timeout`, `--out arquivo.json`.

O que cada rodada mede, por caso: tool certa, argumentos esperados conferem,
argumentos validam contra o `inputSchema` (jsonschema), e se nenhuma tool foi
chamada (conta como erro). O JSON traz também os metadados: backend, modelo,
data, commit git (e se havia alterações locais), número de tools e tamanho das
definições em caracteres.

**Os dois backends medem coisas diferentes.** O `api` manda todas as definições
de uma vez, como um cliente MCP comum. O `claude-cli` usa o Claude Code, que
carrega as tools MCP por *tool search* (no início só os nomes; a primeira chamada
costuma ser `ToolSearch`, registrada em `pre_calls`). Ele mede o cenário Claude
Code, não o de um cliente que carrega tudo. Compare rodadas do mesmo backend.
No `claude-cli` o `--system-prompt` substitui o do Claude Code, mas plugins MCP
do usuário (fonte `plugin`) ainda podem aparecer em `mcp_servers`.

**Qual chamada é julgada.** No `claude-cli`, leituras preparatórias não decidem o
caso: `get_revit_model_info` antes de `create_walls` é o comportamento que as instruções
pedem. A rodada segue (até 6 turnos; o servidor falso responde às leituras sem
dados e manda continuar) até o modelo chamar uma tool esperada ou qualquer tool de
escrita, e essa é a chamada julgada; as leituras anteriores ficam em `pre_calls`.
Se ele só ler, conta a primeira leitura (uma leitura errada continua errada). O
backend `api` ainda julga só a primeira chamada (um turno).

Sem fallback de modelo: uma recusa ou resposta sem tool conta como erro do caso,
para que o resultado seja sempre do modelo pedido.

## Comparar antes e depois

```bash
uv run --frozen python scripts/eval_tool_selection.py --compare evals/runs/antes.json evals/runs/depois.json
```

Mostra os totais de cada rodada e, por caso, a taxa de tool certa e de
argumentos certos em A e B, com as tools chamadas. Casos que mudaram levam `*`.
Use `--repeat 3` ou mais nas duas rodadas: uma rodada só é ruidosa.

Depois de renomear ou juntar tools, atualize `expected_tool`/`expected_args`
nos casos (os `id` e os `prompt` ficam iguais, para a comparação por caso fazer
sentido) e rode `--check-cases`.

## Formato dos casos

```json
{"id": "doc_tags", "area": "documentação",
 "prompt": "Etiqueta todas as portas da vista 'Planta Térreo'.",
 "expected_tool": "tag_elements",
 "expected_args": {"dry_run": true, "category": {"contains": ["porta", "door"]}},
 "notes": "..."}
```

- `expected_tool`: nome ou lista de nomes aceitáveis. Com lista, as chaves de
  `expected_args` precisam existir em todas; ou use `expected_args_by_tool`
  (`{"tool": {...}}`).
- `expected_args`: subconjunto a conferir. Valor literal = igualdade (texto sem
  diferença de maiúsculas e acentos). Comparadores: `{"contains": x}` (ou lista
  de alternativas), `{"one_of": [...]}`, `{"present": true}`, `{"absent": true}`.
- Chave omitida na chamada vale o `default` do schema. Ex.: `dry_run` omitido
  conta como `true`, porque a tool faz a prévia por padrão.
