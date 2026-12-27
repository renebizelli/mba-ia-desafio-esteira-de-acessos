# Esteira de acessos da Nimbus

Um pedido do RH em texto livre vira exatamente os acessos previstos na política. Cada acesso é criado uma única vez, e o que é sensível só entra depois da aprovação do gestor. A solução usa Google ADK 2.17.1 e fica no pacote [`esteira/`](esteira/).

**O modelo lê o pedido, a política decide o acesso e o código garante que ele aconteça uma vez só.**

## Arquitetura

### O grafo

O workflow está em [`esteira/workflow.py`](esteira/workflow.py), na função `criar_workflow`.

```mermaid
flowchart TD
    START([START]) --> preparar_leitura
    preparar_leitura --> ler_pedido[["ler_pedido (agente Gemini)"]]
    ler_pedido --> conferir_pedido{"conferir_pedido (MCP)"}

    conferir_pedido -- perguntar --> perguntar_ao_rh[/"perguntar_ao_rh (pausa)"/]
    perguntar_ao_rh --> preparar_leitura

    conferir_pedido -- admissao --> planejar_admissao
    planejar_admissao --> criar["criar_email | criar_github | criar_chat | criar_nuvem"]
    planejar_admissao --> pedir_aprovacao[/"pedir_aprovacao (pausa)"/]
    pedir_aprovacao --> aplicar_decisao
    aplicar_decisao --> sens["criar_*_sensivel (um nó por sistema)"]
    criar --> juntar_admissao((juntar_admissao))
    sens --> juntar_admissao

    conferir_pedido -- desligamento --> planejar_desligamento
    planejar_desligamento --> revogar["revogar_email | revogar_github | revogar_chat | revogar_nuvem"]
    revogar --> juntar_desligamento((juntar_desligamento))

    juntar_admissao --> concluir
    juntar_desligamento --> concluir
```

As caixas com `|` agrupam quatro nós que rodam em paralelo.

### O agente

Existe um só agente, `ler_pedido`, em [`esteira/agente.py`](esteira/agente.py). Ele recebe o texto do RH e devolve um `PedidoLido` (`output_schema`) com tipo, pessoa, time, cargo e nível, **com as palavras do RH**.

- **Não devolve ids.** Traduzir "engenheira de software plena" para `engenheiro-de-software` e `pleno` é trabalho de código. Modelos menores trocam cargo e nível, e aqui essa troca não passa.
- **Não tem ferramentas.** A conferência no diretório é feita por código, via MCP. Assim cada leitura custa uma chamada ao modelo, e não há o caso da resposta vazia depois de uma ferramenta.
- **Usa um modelo leve, `gemini-3.5-flash-lite`.** Na medição de 26/12/2026 ele leu o pedido do Rodrigo em 1,3 s. O `gemini-3.8-flash` respondeu 503 ou passou de 50 s. Qualquer modelo pode ter picos de 503, e por isso a leitura é repetida. O modelo leve basta porque ele só copia trechos, e o código confere tudo depois.
- **Não vê a política.** Nada no texto do pedido consegue pedir um acesso a mais.
- **Leitura que falha é refeita.** O `after_model_callback` transforma resposta vazia em erro, e o agente tem limite de 60 s por leitura. O `RetryConfig` dele repete nesses casos e quando o JSON sai do esquema. Os erros 429 e 5xx do Gemini são repetidos pelo próprio cliente.

### Os nós

| Nó | O que faz | Por que existe |
| --- | --- | --- |
| `preparar_leitura` | Monta a entrada do agente com o pedido, as perguntas e as respostas | O agente relê a conversa inteira e uma resposta curta ("Dados") tem contexto |
| `ler_pedido` | Agente que localiza os dados no texto | É a única etapa que precisa entender português |
| `conferir_pedido` | Resolve os dados no diretório pelo MCP e escolhe a rota | Só aceita o que existe no diretório **e** está escrito no texto do RH |
| `perguntar_ao_rh` | `RequestInput` do tipo `dado_faltante` | Pausa o grafo antes de qualquer criação |
| `planejar_admissao` | Aplica a política e separa comuns e sensíveis | A decisão de acesso fica em um nó de código |
| `criar_email`, `criar_github`, `criar_chat`, `criar_nuvem` | Criam os acessos comuns | Um nó por sistema dá o paralelismo e uma repetição independente para cada um |
| `pedir_aprovacao` | `RequestInput` do tipo `aprovacao`, com o gestor e os acessos | Pausa só o próprio ramo: os acessos comuns seguem |
| `aplicar_decisao` | Libera a lista sensível só com `true` | Uma recusa é uma lista vazia, não um erro |
| `criar_*_sensivel` | Criam os sensíveis aprovados, também em paralelo | Usam a mesma função dos comuns, com a mesma proteção |
| `planejar_desligamento` | Lista todo time, canal e papel que a política cita | A busca não depende do time atual da pessoa |
| `revogar_email`, `revogar_github`, `revogar_chat`, `revogar_nuvem` | Removem o que a pessoa tem | Um sistema fora do ar não segura os outros |
| `juntar_admissao`, `juntar_desligamento` | `JoinNode` que espera todos os ramos | O pedido só conclui quando os quatro sistemas terminam |
| `concluir` | Anota a conclusão na trilha | É o nó final único do grafo |

### Os outros módulos

| Arquivo | Papel |
| --- | --- |
| [`esteira/api.py`](esteira/api.py) | Rotas FastAPI do contrato |
| [`esteira/servico.py`](esteira/servico.py) | `App` e `Runner` do ADK; abre, retoma e consulta pedidos |
| [`esteira/conferencia.py`](esteira/conferencia.py) e [`esteira/textos.py`](esteira/textos.py) | Conferência do pedido, comparação de textos e endereço de e-mail |
| [`esteira/diretorio.py`](esteira/diretorio.py) | Cliente MCP do diretório |
| [`esteira/politica.py`](esteira/politica.py) | Cálculo dos acessos a partir de `dados/politica.json` |
| [`esteira/sistemas.py`](esteira/sistemas.py) | Clientes HTTP dos quatro sistemas |
| [`esteira/provisionamento.py`](esteira/provisionamento.py) | Criação e revogação idempotentes |
| [`esteira/repositorio.py`](esteira/repositorio.py) | SQLite com pedidos, acessos e trilha |
| [`esteira/trilha.py`](esteira/trilha.py) | Plugin que anota perguntas, respostas, decisões e falhas |

### Estado e retomada

A sessão do ADK tem o mesmo id do pedido e fica em `var/sessoes.db` (`DatabaseSessionService`). Os pedidos, os acessos e a trilha ficam em `var/esteira.db`. Depois de um reinício, `Esteira.responder` envia um `FunctionResponse` com o id da pendência. O ADK refaz o estado do grafo a partir dos eventos gravados, sem rodar de novo os nós que já terminaram.

Enquanto uma rodada está em andamento, um `GET` do mesmo pedido mostra `aguardando_resposta` com `pendencia` nula, porque o contrato não tem uma situação "em andamento".

### A trilha

`GET /pedidos/{pedido_id}/trilha` devolve as etapas em ordem: `pedido_recebido`, `pedido_extraido`, `pergunta_ao_rh`, `resposta_do_rh`, `acessos_planejados`, `aprovacao_solicitada`, `decisao_do_gestor`, `chamada_ao_sistema`, `falha_no_passo`, `pedido_concluido` e `pedido_falhou`.

### Limites do ADK encontrados

- **A saída do agente não chega ao plugin como saída de nó.** Por isso `conferir_pedido` anota o pedido extraído, e não o `TrilhaPlugin`.
- **O `JoinNode` espera todos os predecessores, inclusive os de um ramo que não rodou.** Um desvio condicional para os sensíveis travaria a junção. Por isso os nós `criar_*_sensivel` sempre rodam, e recebem uma lista vazia quando não há o que criar.
- **A repetição do `RetryConfig` roda o nó inteiro de novo.** Sem cuidado, isso duplicaria o que a tentativa anterior criou. Por isso o corpo dos nós é idempotente (garantia 3).
- **A contagem de tentativas não sobrevive a um reinício.** Isso não afeta as garantias, porque a nova execução também consulta antes de escrever.

## Garantias

### 1. Quem decide acesso é a política

[`esteira/politica.py`](esteira/politica.py), função `calcular_acessos`, chamada pelo nó `planejar_admissao`:

```python
blocos = (politica["todos"], politica["por_time"][time], politica["por_nivel"][nivel])
...
previstos = list(dict.fromkeys(r for bloco in blocos for r in _recursos(bloco, sistema)))
```

**Por que não depende do modelo:** a função só recebe `time` e `nivel`, que já são ids do diretório. O `PedidoLido` não tem campo de acesso, então o modelo não tem onde pedir um. O time e o nível também passam por [`esteira/conferencia.py`](esteira/conferencia.py), que exige o valor no diretório e no texto do RH:

```python
if id_ and textos.contem_todas(fonte, textos.palavras(opcoes[id_])):
```

Para o time, o cargo sai do texto antes da busca: "engenheira de dados" não serve de prova do time Dados. Um limite honesto: se o RH citar dois times no mesmo texto, é o modelo quem diz qual deles é o da pessoa.

### 2. Nada sensível sem o gestor

[`esteira/workflow.py`](esteira/workflow.py), nós `pedir_aprovacao` e `aplicar_decisao`:

```python
aprovado = node_input.get("aprovado") is True
return {"acessos": ctx.state["sensiveis"] if aprovado else {}}
```

**Por que não depende do modelo:** a separação entre comuns e sensíveis vem do bloco `sensiveis` da política. O gestor vem do diretório. Os nós que criam os sensíveis só recebem a lista depois desse `is True`, e o modelo não participa de nada depois da leitura.

A resposta repetida recebe `409` porque a pendência é consumida uma única vez, em `Repositorio.baixar_pendencia` ([`esteira/repositorio.py`](esteira/repositorio.py)):

```python
"UPDATE pedidos SET pendencia_id = NULL, pendencia = NULL WHERE id = ? AND pendencia_id = ?"
```

### 3. Cada acesso acontece uma vez só

[`esteira/provisionamento.py`](esteira/provisionamento.py), função `garantir_acessos`:

```python
presentes = await sistema.presentes(email, recursos)
for recurso in recursos:
    if recurso not in presentes:
        repo.registrar_intencao(pedido_id, CRIAR, nome, recurso)
        await sistema.criar(email, recurso)
```

Um erro 5xx, 408, 429 ou de conexão vira `SistemaInstavel` ([`esteira/sistemas.py`](esteira/sistemas.py), `Transporte.chamar`). O `RetryConfig` `INSISTIR`, em [`esteira/workflow.py`](esteira/workflow.py), roda o nó de novo, e a nova consulta mostra se a chamada que respondeu erro tinha gravado. É isso que protege a nuvem, que não tem chave de idempotência. No chat há uma segunda proteção, o `Idempotency-Key`, igual em todas as tentativas do mesmo acesso.

**Por que não depende do modelo:** o modelo não faz chamadas aos sistemas e não vê os erros. A repetição e a consulta são código.

### 4. Os quatro sistemas em paralelo

[`esteira/workflow.py`](esteira/workflow.py), nas arestas do grafo:

```python
(planejar_admissao, criar_comuns, juntar_admissao),
```

`criar_comuns` é uma tupla com um nó por sistema. O ADK dispara os quatro ao mesmo tempo, e o `JoinNode` espera todos. Dentro de um mesmo sistema as chamadas são em sequência, para que a consulta e a escrita não concorram entre si.

**Por que não depende do modelo:** o paralelismo está na forma do grafo, montada quando a API sobe.

### 5. Desligamento não deixa sobra

[`esteira/provisionamento.py`](esteira/provisionamento.py), função `revogar_acessos`:

```python
if presentes and (sobras := await sistema.presentes(email, conhecidos)):
    raise SistemaInstavel(f"{nome} ainda mostra acessos depois da remoção: {sobras}")
```

A busca cobre todos os times e canais citados na política (`recursos_conhecidos`, em [`esteira/politica.py`](esteira/politica.py)). Na nuvem, ela cobre todos os papéis da pessoa, até os que a política não cita. O nó remove o que encontrou, consulta de novo e só termina quando não sobra nada. Com o sistema fora do ar, o `INSISTIR` repete por alguns minutos. Se o sistema não voltar nesse tempo, o pedido termina como `falhou`, nunca como `concluido`.

**Por que não depende do modelo:** o e-mail usado na remoção vem do cadastro da pessoa no diretório, e não do texto. Toda chamada leva esse e-mail, então o acesso de outra pessoa não é tocado.

Um limite honesto: só é possível desligar quem está ativo no diretório. O diretório é somente leitura, então uma pessoa admitida pela própria esteira não entra nele. O desligamento dela volta como pergunta ao RH e nada é revogado até o cadastro do diretório incluir a pessoa.

## Como rodar

### Pré-requisitos

- [uv](https://docs.astral.sh/uv/). Ele instala o Python 3.12 se for preciso.
- Uma chave do [Google AI Studio](https://aistudio.google.com/apikey).
- As portas 8000, 8100 e 8765 livres.

### Variáveis do `.env`

Copie o `.env.example` para `.env` (`cp .env.example .env`, ou `copy .env.example .env` no CMD do Windows) e preencha a chave.

| Variável | Obrigatória | Para que serve |
| --- | --- | --- |
| `GOOGLE_API_KEY` | sim | Chave do Google AI Studio |
| `ESTEIRA_MODELO` | não | Modelo do agente. Vazia, usa `gemini-3.5-flash-lite` |

O fluxo do avaliador faz cerca de dez chamadas ao modelo: uma por pedido e uma por resposta do RH.

### Subir tudo

Use três terminais, todos na raiz do projeto.

```
uv sync
uv run nimbus-sistemas     # terminal 1, http://localhost:8100
uv run nimbus-diretorio    # terminal 2, http://localhost:8765/mcp
uv run esteira-api         # terminal 3, http://localhost:8000
```

Para parar a API, use Ctrl+C. Para subir de novo, repita o mesmo comando: os pedidos em espera continuam de onde pararam.

### Experimentar

A documentação interativa fica em `http://localhost:8000/docs`. Pela linha de comando:

```
curl -X POST http://localhost:8000/pedidos -H "Content-Type: application/json" -d "{\"texto\": \"Admissão da Carla Mendes, engenheira de software plena no time de Risco.\"}"
```

No CMD do Windows, rode `chcp 65001` antes, para os acentos chegarem certos. Confira o resultado:

```
uv run nimbus-verificar --pessoa carla.mendes@nimbus.dev --time risco --cargo engenheiro-de-software --nivel pleno
```

Para começar do zero, pare a API, apague `var/esteira.db` e `var/sessoes.db` e chame `POST http://localhost:8100/admin/reset`.
