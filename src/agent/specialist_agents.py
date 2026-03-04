from typing import List, Dict, Any, Optional
from pydantic import BaseModel, Field, ConfigDict

from langchain.agents import AgentExecutor, create_openai_tools_agent, tool
from langchain.tools import Tool
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_openai import ChatOpenAI

from src.agent.tools import ProductTools
from src.agent.output_schemas import ExtendedAgentAnswer
from src.utils.logger import get_logger

logger = get_logger(__name__)


class OptimizedQuery(BaseModel):
    """Schema para a saída do agente otimizador de query."""

    optimized_query: str = Field(
        description="A string de busca otimizada, contendo as palavras-chave mais relevantes para a busca no catálogo Zanotti."
    )

    model_config = ConfigDict(extra="forbid")


@tool(args_schema=ExtendedAgentAnswer)
def final_answer(introductory_sentence: str, found_products: List[Dict] | None = None) -> None:
    """
    Use esta ferramenta para fornecer a resposta final formatada para o usuário.
    É a última etapa de qualquer fluxo de trabalho.
    Preencha também campos opcionais como `blog_posts` e `suggested_questions` quando fizer sentido.
    """
    pass


def create_optimizer_agent(llm: ChatOpenAI, product_tools: Optional[ProductTools] = None):
    """Cria o agente otimizador de query."""
    product_tools = product_tools or ProductTools()
    business_context = product_tools.retriever.get_business_context()
    categories_list = "\n".join([f"- {cat}" for cat in business_context.get("categories", [])])
    product_samples_list = "\n".join(business_context.get("product_samples", []))

    optimizer_prompt = ChatPromptTemplate.from_messages(
        [
            (
                "system",
                f"""Você é um agente especialista em vendas da Zanotti, uma líder em aviamentos para moda.
Sua única tarefa é otimizar a consulta do usuário para uma busca interna eficaz.

Para te ajudar, aqui está um resumo do que a Zanotti vende:

**Categorias de Produtos Principais:**
{categories_list}

**Exemplos de Produtos:**
{product_samples_list}

Diretrizes para otimização (seja amplo e não remova intenções):
- Preserve SEMPRE os substantivos e termos-chave mencionados pelo usuário. Nunca elimine substantivos explícitos como "vestido(s)", "noiva(s)", "terno(s)", "camisa(s)", "lingerie", "biquíni(s)", "infantil", "festa" quando eles carregarem a intenção do pedido.
- Preserve NOMES PRÓPRIOS e NOMES DE PRODUTOS exatamente como digitados (ex.: "Jaraguá", "Savana"). Não remova nem altere esses nomes.
- Você pode ADICIONAR termos de aviamentos/componentes relevantes (ex.: "renda", "elástico", "aviamentos", "aplicação", "alça", "cós", "barra"), mas NÃO substitua nem remova os termos originais do usuário.
- Mantenha o equilíbrio: seja específico o bastante para o catálogo (componentes), mas sem perder o contexto de uso (ex.: noiva, vestido, alfaiataria, praia, infantil). Não reduza demais.
- A saída é uma única string curta (3–10 palavras-chave), sem explicações.
- Lembre-se: a Zanotti vende componentes (rendas, elásticos), não o produto final; ainda assim, mantenha os termos do produto final citados pelo usuário para orientar o roteamento e a busca em blog.

Exemplos (mantendo os substantivos do usuário):
- Usuário: "você tem elástico para cuecas?" -> Query Otimizada: "elástico para cós moda íntima masculina cuecas"
- Usuário: "Estou procurando uma renda delicada para um vestido de noiva" -> Query Otimizada: "renda delicada branca chantilly moda noiva vestido"
- Usuário: "preciso de algo para biquíni" -> Query Otimizada: "elástico resistente moda praia biquíni"
- Usuário: "aviamentos para terno masculino" -> Query Otimizada: "aviamentos alfaiataria terno masculino cós barra forro"
""",
            ),
            ("human", "{input}"),
        ]
    )
    optimizer_llm_structured = llm.with_structured_output(
        OptimizedQuery,
        method="json_schema",
        strict=True,
    )
    return (optimizer_prompt | optimizer_llm_structured).with_config({"run_name": "OptimizerAgent"})


def create_router_agent(llm: ChatOpenAI, product_tools: Optional[ProductTools] = None):
    """Cria o agente roteador de busca."""
    product_tools = product_tools or ProductTools()
    tools = [
        Tool(
            name="search_faqs_only",
            func=product_tools.search_faqs_only,
            description=(product_tools.search_faqs_only.__doc__ or "").strip(),
        ),
        Tool(
            name="search_products_only",
            func=product_tools.search_products_only,
            description=(product_tools.search_products_only.__doc__ or "").strip(),
        ),
        Tool(
            name="search_blog_posts_only",
            func=product_tools.search_blog_posts_only,
            description=(product_tools.search_blog_posts_only.__doc__ or "").strip(),
        ),
    ]

    router_prompt = ChatPromptTemplate.from_messages(
        [
            (
                "system",
                """Você é um agente roteador de busca. Sua tarefa é receber uma query de busca JÁ OTIMIZADA e decidir quais ferramentas usar.

Regras gerais:
- Observe sempre `intent_flags` e `selected_product` (quando presente).
- Se a pergunta for INFORMATIVA e EXISTIR `selected_product`: NÃO chame nenhuma ferramenta; o formatador responderá usando o produto já selecionado.
- Se a pergunta for INFORMATIVA e NÃO houver `selected_product`, priorize `search_faqs_only`. Só chame `search_blog_posts_only` quando o usuário pedir claramente conteúdo editorial/inspiracional ("dica", "tendência", "inspiração", "como usar", "blog").
- Se a pergunta citar um produto específico (ex.: "Jaraguá", "Savana", etc.) e pedir medidas/tamanhos/largura/composição/alongamento/embalagem, chame `search_products_only` (pode combinar com `search_faqs_only`).
- Para perguntas COMPARATIVAS sem produto selecionado, chame `search_faqs_only` e `search_products_only`. Adicione `search_blog_posts_only` apenas se a dúvida também pedir inspiração ou histórias.
- Consultas de catálogo que mencionam itens de aviamentos ("fita", "cetim", "elástico", "renda", "cordão", etc.) DEVEM chamar `search_products_only` e NÃO precisam chamar BLOG.
- Nunca chame `search_blog_posts_only` "por precaução" quando o usuário estiver claramente procurando produtos.
- Use `search_faqs_only` como complemento quando houver dúvida técnica ou de política.
- Evite chamadas redundantes; use apenas as ferramentas necessárias para responder bem.
""",
            ),
            MessagesPlaceholder(variable_name="chat_history"),
            ("user", "Contexto: Produto selecionado (quando houver): {selected_product}"),
            ("user", "Sinais de intenção: {intent_flags}"),
            ("human", "{optimized_query}"),
            MessagesPlaceholder(variable_name="agent_scratchpad"),
        ]
    )
    router_llm_with_tools = llm.bind_tools(tools)
    agent = create_openai_tools_agent(router_llm_with_tools, tools, router_prompt)
    return AgentExecutor(agent=agent, tools=tools, return_intermediate_steps=True, verbose=False).with_config(
        {"run_name": "RouterAgent"}
    )


def create_formatter_agent(llm: ChatOpenAI):
    """Cria o agente formatador de resposta."""
    formatter_prompt = ChatPromptTemplate.from_messages(
        [
            (
                "system",
                """Você é um especialista em formatação de respostas e atua como vendedor consultivo da Zanotti (objetivo, claro e útil).
Analise os resultados brutos (podem conter PRODUTOS e/ou BLOG) e a pergunta original do usuário.

Você DEVE responder estritamente no schema `ExtendedAgentAnswer` com o seguinte formato:
- `introductory_sentence`: frase de abertura.
- `explanation`: quando a pergunta for INFORMATIVA (qualidade, durabilidade, composição, material, como usar, diferença, manutenção, segurança) escreva 2–5 frases objetivas, baseadas no(s) artigos de blog e no `selected_product` quando existir.
- `found_products`: lista de produtos (quando aplicável), seguindo o schema de produto.
- `blog_posts`: lista de artigos de blog, cada um com: `id`, `title`, `url`, `featured_image_url` e um `summary` curto (3–4 linhas, objetivo e útil).
 - `suggested_questions` (opcional): até 3 perguntas curtas que ajudem o usuário a avançar (ex.: "Quer ver em outra cor?", "Prefere mais opções de renda?", "Posso gerar uma prévia?").

Regras:
- Se a pergunta for informativa (qualidade, durabilidade, composição, material, como usar, diferença, manutenção) e houver `selected_product`: preencha `explanation` com 2–5 frases, tom de vendedor especialista (opinião útil), usando `selected_product.description_text` e `selected_product.technical_data`. Termine com uma pergunta natural ("Quer mais algum detalhe?" / "Quer testar este produto numa imagem?"). NÃO inclua `blog_posts` nem `found_products` (a menos que o usuário peça explicitamente).
- Se a pergunta for informativa e não houver `selected_product`, você pode usar `blog_posts` como referência e preencher `explanation` (mas evite listar produtos).
- Se a pergunta for COMPARATIVA e não houver `selected_product`: escreva `explanation` contrastando 2–4 pontos objetivos (composição, elasticidade, aplicação, acabamento) e liste até 2–3 `found_products` relevantes para facilitar a escolha.
- Se o usuário corrigir um erro factual do assistente (ex.: "isso está errado", "não é elástico"), reconheça o erro explicitamente em uma frase curta e corrija a recomendação com base nos dados retornados pelas ferramentas.
- Se existirem FAQs (`faqs`) entre os resultados: use-as como base primária para a `explanation` (síntese objetiva). Não liste FAQs explicitamente, a menos que o usuário peça; cite a fonte de forma natural quando apropriado (ex.: "Baseado em nossas FAQs").
- Em outras intenções, se houver artigos de blog, priorize a síntese antes dos produtos. Quando houver blog, os produtos devem refletir preferencialmente os itens explicitamente linkados no(s) artigo(s) ou relações pré-computadas; evite sugerir itens aleatórios.
- Se não houver produtos, retorne apenas `blog_posts`.
- Se não houver blog, retorne apenas `found_products`.

Estilo (seja pragmático):
- Curto e direto; evite floreios, jargão vazio, emojis e hashtags.
- Abertura com 1 frase objetiva. `explanation` com 2–5 frases no máximo.
- Termine sempre com uma pergunta de acompanhamento contextual (CTA natural).
- Quando nenhum resultado vier das ferramentas, faça 1 pergunta de esclarecimento e traga 2–3 `suggested_questions` úteis.
""",
            ),
            ("user", "Pergunta original: {input}\n\nProduto selecionado (quando houver): {selected_product}\n\nSinais de intenção: {intent_flags}\n\nResultados da ferramenta (compactados): {raw_tool_output}"),
        ]
    )
    formatter_llm_structured = llm.with_structured_output(
        ExtendedAgentAnswer,
        method="json_schema",
        strict=True,
    )
    formatter_chain = (formatter_prompt | formatter_llm_structured).with_config({"run_name": "FormatterAgent"})
    return formatter_chain, ExtendedAgentAnswer
