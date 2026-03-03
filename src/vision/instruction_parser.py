import re
from typing import Tuple


def parse_instruction(edit_instruction: str) -> Tuple[str, str]:
    """Extrai o objeto de interesse e monta o prompt de localização.

    Args:
        edit_instruction: Instrução textual de edição, por exemplo
            "troque a cor da lingerie para vermelho".

    Returns:
        Uma tupla contendo:
        - object_to_find: O nome do objeto extraído da instrução.
        - location_prompt: Um prompt para o modelo de visão localizar o objeto.
    """
    pattern = r"(?:da|do|de)\s+(.+?)(?:\s+para|\s*$)"
    match = re.search(pattern, edit_instruction, re.IGNORECASE)
    object_to_find = match.group(1).strip() if match else edit_instruction.strip()

    location_prompt = f"""
Analise a imagem. Encontre o centro do objeto: '{object_to_find}'.
Responda apenas com um JSON contendo as chaves 'x' e 'y' com as coordenadas do centro do objeto.
Exemplo de resposta: {{"x": 250, "y": 300}}
"""
    return object_to_find, location_prompt.strip()
