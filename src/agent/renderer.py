import html
import json
import re
from typing import List, Dict, Any


def parse_colors_field(colors_field: Any) -> List[Dict[str, str]]:
    """
    Normaliza o campo de cores que pode ser uma string JSON, lista, ou None.
    Retorna sempre uma lista de dicionários com 'name' e 'hex'.
    """
    if not colors_field:
        return []
    if isinstance(colors_field, list):
        return colors_field
    if isinstance(colors_field, str):
        try:
            return json.loads(colors_field)
        except json.JSONDecodeError:
            # Fallback para string simples, embora menos comum agora
            return [{"name": c.strip(), "hex": ""} for c in colors_field.split(",")]
    return []


def render_color_swatches(colors: List[Dict[str, str]]) -> str:
    """
    Gera HTML com swatches (círculos de cor) para exibir as cores.
    """
    swatches = []
    parsed_colors = parse_colors_field(colors)
    if not parsed_colors:
        return ""

    for color in parsed_colors:
        name = html.escape((color.get("name") or "").strip())
        hex_code = (color.get("hex") or color.get("hex_code") or "#cccccc").strip()
        swatches.append(
            f'<span title="{name or hex_code}" style="display:inline-block;width:16px;height:16px;border-radius:50%;background:{hex_code};margin-right:6px;border:1px solid #ddd;vertical-align:middle"></span>'
        )
    if not swatches:
        return ""
    return '<div style="margin-top: 8px;">' + "".join(swatches) + "</div>"


def render_product_card(product: Dict[str, Any]) -> str:
    """
    Gera o HTML para um único card de produto.
    """
    product_id = product.get("id", 0)
    name = html.escape(product.get("name", "Produto sem nome"))
    description = html.escape(product.get("description", "")[:150] + "...")  # Limita a descrição
    image_url = (product.get("image_urls") or [""])[0]
    colors = product.get("colors", [])
    color_swatches_html = render_color_swatches(colors)

    # Placeholder para imagem, caso não exista
    placeholder_svg = "data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='100' height='100'><rect width='100%' height='100%' fill='%23f4f4f4'/><text x='50%' y='50%' dominant-baseline='middle' text-anchor='middle' fill='%23999' font-size='14'>sem imagem</text></svg>"

    return f"""
    <div style="display: flex; align-items: flex-start; margin-bottom: 15px; border: 1px solid #eee; padding: 10px; border-radius: 8px;">
        <img src="{image_url}" alt="{name}" style="max-width:100px; border-radius:8px; vertical-align: middle; margin-right: 10px; cursor: pointer;" onclick="showProductModal('{image_url}', '{name}', {product_id}); return false;" onerror="this.onerror=null;this.src='{placeholder_svg}';">
        <div>
            <a href="#" onclick="showProductModal('{image_url}', '{name}', {product_id}); return false;" style="text-decoration: none; color: inherit; font-weight: bold;">
                <b>{name} (ID: {product_id})</b>
            </a>
            <br>
            <p style="font-size: 0.9em; color: #555; margin-top: 5px;">{description}</p>
            {color_swatches_html}
        </div>
    </div>
    """


def render_product_list(products: List[Dict[str, Any]]) -> str:
    """
    Gera o HTML para uma lista de produtos, chamando render_product_card para cada um.
    """
    if not products:
        return "<p>Não encontrei produtos correspondentes à sua busca.</p>"

    cards_html = "".join([render_product_card(p) for p in products])
    return cards_html


def render_image_preview(base64_image: str, color: str) -> str:
    """
    Gera o HTML para a prévia da imagem gerada.
    """
    return f"""
    <p>Claro! Aqui está a prévia na cor {color}:</p>
    <img src="data:image/png;base64,{base64_image}" alt="Prévia do produto na cor {color}" style="max-width: 100%; border-radius: 8px; margin-top: 10px; cursor: pointer;" onclick="showImageModal(this.src)" />
    """
