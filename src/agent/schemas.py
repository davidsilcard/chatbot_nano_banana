from pydantic import BaseModel, Field, ConfigDict
from typing import List, Optional


class RelevantProducts(BaseModel):
    """
    Um modelo para estruturar a lista de produtos relevantes
    identificados pelo LLM a partir do contexto.
    """

    introductory_sentence: str = Field(description="Uma frase introdutória para apresentar os produtos encontrados.")
    product_ids: List[int] = Field(
        description="Uma lista de IDs dos produtos do contexto que são mais relevantes para a consulta do usuário."
    )


class ProductSchema(BaseModel):
    """
    Define a estrutura de dados esperada para um produto retornado pelas ferramentas.
    Isso garante consistência e robustez.
    """

    id: int
    name: str
    description: Optional[str] = None
    image_urls: List[str] = Field(default_factory=list)
    table: Optional[str] = None  # Para saber se veio de 'products' ou 'blog_posts'

    # Permite campos extras que não estão no schema, sem dar erro.
    model_config = ConfigDict(extra="allow")
