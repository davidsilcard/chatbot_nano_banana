from pydantic import BaseModel, Field, ConfigDict
from typing import List, Optional


class TechnicalDataEntry(BaseModel):
    """Par chave/valor para representar dados técnicos em schema estrito."""

    key: str
    value: str

    model_config = ConfigDict(extra="forbid")


class OutputProductSchema(BaseModel):
    """
    Schema estrito de produto para Structured Outputs.
    Mantém apenas campos conhecidos para compatibilidade com `strict=True`.
    """

    id: int
    name: str
    description: Optional[str] = None
    image_urls: List[str] = Field(default_factory=list)
    table: Optional[str] = None
    url: Optional[str] = None
    category: Optional[str] = None
    description_text: Optional[str] = None
    featured_image_url: Optional[str] = None
    technical_data: Optional[List[TechnicalDataEntry]] = None

    model_config = ConfigDict(extra="forbid")


class AgentAnswer(BaseModel):
    """
    Define a estrutura de resposta final do agente.
    O agente DEVE preencher este schema.
    """

    introductory_sentence: str = Field(
        description="Uma frase amigável e contextual para apresentar os resultados ou fazer uma pergunta de acompanhamento."
    )
    explanation: Optional[str] = Field(
        default=None,
        description="Texto explicativo (2–5 frases) quando a intenção for informativa, especialmente sobre um produto selecionado.",
    )
    found_products: Optional[List[OutputProductSchema]] = Field(
        None, description="Uma lista de produtos ou artigos de blog encontrados pela ferramenta de busca."
    )

    model_config = ConfigDict(extra="forbid")

class BlogItem(BaseModel):
    """Item de blog com resumo e, opcionalmente, produtos relacionados."""

    id: int
    title: str
    url: Optional[str] = None
    featured_image_url: Optional[str] = None
    summary: Optional[str] = None
    related_products: Optional[List[OutputProductSchema]] = None

    model_config = ConfigDict(extra="forbid")


class ExtendedAgentAnswer(AgentAnswer):
    """
    Versão estendida que permite retornar também artigos de blog estruturados.
    Mantém compatibilidade com AgentAnswer (found_products).
    """

    blog_posts: Optional[List[BlogItem]] = None
    # Sugestões rápidas para avançar a conversa (opcionais)
    suggested_questions: Optional[List[str]] = None

    model_config = ConfigDict(extra="forbid")
