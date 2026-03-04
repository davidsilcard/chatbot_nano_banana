from typing import Any, Dict, List, Optional
import re
import unicodedata

from pydantic import ValidationError
from ..vision.image_utils import image_to_base64_string
from ..rag.hybrid_search import HybridSearch
from ..rag.retriever import Retriever
from ..vision.image_processor import ImageProcessor
from .schemas import ProductSchema
from .tool_gateway import ToolGateway, ToolGatewayConfig
from src.config.settings import get_settings
from src.utils.logger import get_logger

logger = get_logger(__name__)


class ProductTools:
    """
    A collection of tools related to product search and management that
    o agente vendedor pode usar.
    """

    def __init__(self):
        """Initializes the tools, setting up necessary components like the search retriever."""
        logger.info("Initializing ProductTools...")
        self.image_processor = ImageProcessor()
        self.hybrid_search = HybridSearch()
        self.retriever = Retriever()  # Usaremos para buscas diretas por ID
        settings = get_settings()
        self.tool_gateway = ToolGateway(
            config=ToolGatewayConfig(
                mode=settings.TOOL_CONNECTOR_MODE,
                mcp_proxy_url=settings.MCP_PROXY_URL,
                timeout_seconds=settings.MCP_REQUEST_TIMEOUT_SECONDS,
                auth_token=settings.MCP_PROXY_AUTH_TOKEN,
            ),
            local_handlers={
                "search_products_only": self._search_products_only_local,
                "search_faqs_only": self._search_faqs_only_local,
                "search_blog_posts_only": self._search_blog_posts_only_local,
            },
        )
        logger.info("HybridSearch component initialized for ProductTools.")

    def _validate_and_normalize_results(self, raw_results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Valida e normaliza uma lista de resultados brutos da busca para o formato ProductSchema.
        """
        try:
            logger.debug(f"Normalizing {len(raw_results)} raw results.")

            validated_results = []
            for item in raw_results:
                try:
                    # Extrai metadados e unifica campos para o ProductSchema
                    # Ponto 2: Passamos todos os metadados para o schema, garantindo manutenibilidade.
                    metadata = item.get("metadata", {}) or {}
                    item_data = metadata.copy()  # Começamos com todos os campos dos metadados

                    # Normaliza os campos principais que o schema espera
                    item_data["id"] = item.get("id")  # O ID já é o parent_id após o enriquecimento
                    item_data["name"] = metadata.get("name") or metadata.get("title")
                    item_data["description"] = item.get("description")  # 'description' é o 'chunk_text'
                    item_data["table"] = item.get("table")
                    # Preserva a URL do produto/artigo para o frontend
                    if metadata.get("url"):
                        item_data["url"] = metadata.get("url")

                    # Ponto 3: Lógica explícita e correta para popular as URLs das imagens.
                    # Se for um produto, pegue 'image_urls' dos metadados.
                    # Se for um post de blog, pegue 'featured_image_url'.
                    if item_data["table"] == "products":
                        item_data["image_urls"] = metadata.get("image_urls", [])
                        if item_data["image_urls"]:
                            logger.debug(
                                f"Normalizando produto ID {item_data['id']}: Encontradas {len(item_data['image_urls'])} imagens."
                            )

                    elif item_data["table"] == "blog_posts":
                        item_data["image_urls"] = (  # yapf: disable
                            [metadata.get("featured_image_url")] if metadata.get("featured_image_url") else []
                        )
                    else:
                        item_data["image_urls"] = []

                    # Lógica de fallback para o nome, caso não esteja nos metadados
                    if not item_data["name"]:
                        # Pega as primeiras 5 palavras da descrição como um nome provisório
                        desc_words = (item_data.get("description", "") or "").split()
                        item_data["name"] = " ".join(desc_words[:5]) + "..."

                    # Valida com Pydantic e converte para dicionário
                    validated_product = ProductSchema(**item_data)
                    validated_results.append(validated_product.model_dump(exclude_none=True))
                except ValidationError as e:
                    logger.error(f"Item de busca inválido foi descartado. ID: {item.get('id')}. Erro: {e}")
            return validated_results
        except Exception as e:
            logger.error(f"An error occurred during result normalization: {e}")
            return [{"error": "Failed to retrieve products."}]

    def _normalize_faq_results(self, raw_results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Normaliza resultados de FAQs para um formato simples, apropriado para o formatador.
        Campos: id, table='faqs', question, answer_text (curta), url.
        """
        out: List[Dict[str, Any]] = []
        for item in raw_results or []:
            try:
                if item.get("table") != "faqs":
                    # tolerante: aceita itens já mapeados como 'faqs'
                    pass
                meta = item.get("metadata", {}) or {}
                q = meta.get("title") or meta.get("question") or ""
                ans = item.get("description") or meta.get("answer_text") or ""
                url = meta.get("url") or ""
                out.append({
                    "id": item.get("id"),
                    "table": "faqs",
                    "question": q,
                    "answer_text": ans,
                    "url": url,
                })
            except Exception:
                continue
        return out

    def _coerce_tool_list_output(self, output: Any) -> List[Dict[str, Any]]:
        """
        Normaliza resposta do conector (local/MCP) para lista de dicts.
        Aceita:
        - list[dict]
        - dict com chave `results` ou `data` contendo list[dict]
        """
        if isinstance(output, list):
            return output
        if isinstance(output, dict):
            for key in ("results", "data"):
                value = output.get(key)
                if isinstance(value, list):
                    return value
        return [{"error": "Resposta inválida do conector de ferramentas."}]

    def _normalize_text(self, value: Any) -> str:
        raw = str(value or "").strip().lower()
        if not raw:
            return ""
        normalized = unicodedata.normalize("NFKD", raw)
        return "".join(ch for ch in normalized if not unicodedata.combining(ch))

    def _extract_requested_widths_mm(self, query: str) -> List[float]:
        text = self._normalize_text(query)
        widths: List[float] = []
        for match in re.finditer(r"(\d+(?:[.,]\d+)?)\s*mm\b", text):
            try:
                widths.append(float(match.group(1).replace(",", ".")))
            except ValueError:
                continue
        return widths

    def _extract_query_terms(self, query: str) -> List[str]:
        text = self._normalize_text(query)
        stopwords = {
            "de",
            "do",
            "da",
            "dos",
            "das",
            "para",
            "por",
            "com",
            "sem",
            "e",
            "ou",
            "a",
            "o",
            "os",
            "as",
            "um",
            "uma",
            "uns",
            "umas",
            "no",
            "na",
            "nos",
            "nas",
            "mm",
        }
        tokens = re.findall(r"[a-z0-9]+", text)
        return [tok for tok in tokens if len(tok) >= 3 and tok not in stopwords]

    def _td_get(self, technical_data: Dict[str, Any], *keys: str) -> str:
        if not isinstance(technical_data, dict):
            return ""
        for key in keys:
            value = technical_data.get(key)
            if value:
                return str(value)
        norm_map: Dict[str, str] = {}
        for k, v in technical_data.items():
            nk = self._normalize_text(k)
            if nk:
                norm_map[nk] = str(v or "")
        for key in keys:
            value = norm_map.get(self._normalize_text(key))
            if value:
                return value
        return ""

    def _extract_requested_stretch_cm(self, query: str) -> Dict[str, Any]:
        text = self._normalize_text(query)
        ranges: List[tuple[float, float]] = []
        singles: List[float] = []

        for match in re.finditer(r"(\d+(?:[.,]\d+)?)\s*(?:a|ate|-)\s*(\d+(?:[.,]\d+)?)\s*cm\b", text):
            try:
                start = float(match.group(1).replace(",", "."))
                end = float(match.group(2).replace(",", "."))
                ranges.append((min(start, end), max(start, end)))
            except ValueError:
                continue

        for match in re.finditer(r"(\d+(?:[.,]\d+)?)\s*cm\b", text):
            try:
                singles.append(float(match.group(1).replace(",", ".")))
            except ValueError:
                continue

        return {"ranges": ranges, "singles": singles}

    def _extract_packaging_terms(self, query: str) -> Dict[str, Any]:
        text = self._normalize_text(query)
        packaging_types = [p for p in ("carretel", "enfesto", "disco") if p in text]
        packaging_tokens: List[str] = []

        for match in re.finditer(r"\b\d+\s*x\s*\d+\b", text):
            packaging_tokens.append(match.group(0).replace(" ", ""))
        for match in re.finditer(r"\b\d+\s*x\s*\d+\s*=\s*\d+\s*m\b", text):
            packaging_tokens.append(match.group(0).replace(" ", ""))
        for match in re.finditer(r"\b\d+(?:[.,]\d+)?\s*m\b", text):
            packaging_tokens.append(match.group(0).replace(" ", ""))

        dedup_tokens: List[str] = []
        seen = set()
        for token in packaging_tokens:
            if token in seen:
                continue
            dedup_tokens.append(token)
            seen.add(token)

        return {"types": packaging_types, "tokens": dedup_tokens}

    def _extract_composition_terms(self, query: str) -> List[str]:
        text = self._normalize_text(query)
        vocab = (
            "poliester",
            "elastodieno",
            "elastano",
            "poliamida",
            "algodao",
            "seda",
            "nylon",
            "viscose",
            "latex",
            "lastex",
        )
        return [term for term in vocab if term in text]

    def _extract_line_terms(self, query: str) -> List[str]:
        text = self._normalize_text(query)
        vocab = (
            "embutir",
            "debrum",
            "alca",
            "base",
            "bico",
            "vies",
            "renda",
            "fio",
            "fita",
            "fitas de cetim",
            "fita rigida",
            "cintura",
            "diferenciado",
        )
        line_terms = [term for term in vocab if term in text]

        if "linha" in text:
            match = re.search(r"linha\s+([a-z0-9/\- ]{3,40})", text)
            if match:
                phrase = match.group(1).strip()
                # reduz ruido quando vem frase longa
                phrase_tokens = [tok for tok in phrase.split() if len(tok) >= 3][:3]
                if phrase_tokens:
                    line_terms.append(" ".join(phrase_tokens))

        dedup_terms: List[str] = []
        seen = set()
        for term in line_terms:
            if term in seen:
                continue
            dedup_terms.append(term)
            seen.add(term)
        return dedup_terms

    def _has_structured_signal(self, query: str) -> bool:
        text = self._normalize_text(query)
        if self._extract_requested_widths_mm(query):
            return True
        stretch = self._extract_requested_stretch_cm(query)
        if stretch["ranges"] or stretch["singles"]:
            return True
        packaging = self._extract_packaging_terms(query)
        if packaging["types"] or packaging["tokens"]:
            return True
        if self._extract_composition_terms(query):
            return True
        if self._extract_line_terms(query):
            return True
        tech_words = (
            "largura",
            "composicao",
            "composicao",
            "alongamento",
            "embalagem",
            "carretel",
            "enfesto",
            "disco",
            "linha",
        )
        return any(word in text for word in tech_words)

    def _product_stretch_cm_values(self, product: Dict[str, Any]) -> List[float]:
        td = self._product_technical_data(product)
        stretch = self._normalize_text(self._td_get(td, "Alongamento"))
        values: List[float] = []
        for match in re.finditer(r"(\d+(?:[.,]\d+)?)\s*cm\b", stretch):
            try:
                values.append(float(match.group(1).replace(",", ".")))
            except ValueError:
                continue
        return values

    def _product_packaging_blob(self, product: Dict[str, Any]) -> str:
        td = self._product_technical_data(product)
        parts = [
            self._td_get(td, "Embalagem Carretel"),
            self._td_get(td, "Embalagem Enfesto"),
            self._td_get(td, "Embalagem Disco"),
            self._td_get(td, "Embalagem"),
            self._td_get(td, "Informações", "Informacoes"),
        ]
        return " ".join(self._normalize_text(part) for part in parts if part)

    def _search_products_by_technical_criteria(self, query: str, limit: int = 24) -> List[Dict[str, Any]]:
        if not self._has_structured_signal(query):
            return []

        catalog_rows = self.retriever.fetch_products_catalog(limit=500)
        if not catalog_rows:
            return []

        widths = self._extract_requested_widths_mm(query)
        stretch_criteria = self._extract_requested_stretch_cm(query)
        composition_terms = self._extract_composition_terms(query)
        line_terms = self._extract_line_terms(query)
        packaging = self._extract_packaging_terms(query)
        query_terms = self._extract_query_terms(query)
        query_text = self._normalize_text(query)

        strict_signals = int(bool(widths)) + int(bool(stretch_criteria["ranges"] or stretch_criteria["singles"])) + int(
            bool(composition_terms)
        ) + int(bool(line_terms)) + int(bool(packaging["types"] or packaging["tokens"]))

        candidates: List[tuple[float, Dict[str, Any]]] = []
        for row in catalog_rows:
            product = {
                "id": row.get("id"),
                "name": row.get("name"),
                "category": row.get("category"),
                "description": row.get("description_text"),
                "description_text": row.get("description_text"),
                "technical_data": row.get("technical_data") or {},
            }
            td = self._product_technical_data(product)
            line_text = self._normalize_text(self._td_get(td, "Linha"))
            composition_text = self._normalize_text(self._td_get(td, "Composição", "Composicao"))
            packaging_blob = self._product_packaging_blob(product)
            stretch_values = self._product_stretch_cm_values(product)

            score = 0.0
            hard_fail = False

            if widths:
                mm_values = self._product_mm_values(product) + self._product_name_numeric_values(product)
                if not mm_values:
                    hard_fail = True
                else:
                    min_delta = min(abs(mm - req) for mm in mm_values for req in widths)
                    if min_delta <= 0.05:
                        score += 8.0
                    elif min_delta <= 1.0:
                        score += 4.0
                    else:
                        hard_fail = True

            if line_terms:
                line_matches = sum(1 for term in line_terms if term in line_text)
                if line_matches:
                    # Mantém consulta por `Linha` útil mesmo quando esse é o único critério técnico.
                    score += 3.0 * line_matches
                elif "linha" in query_text:
                    hard_fail = True

            if composition_terms:
                comp_matches = sum(1 for term in composition_terms if term in composition_text)
                if comp_matches:
                    score += 2.5 * comp_matches
                elif any(term in query_text for term in ("composicao", "composição", "material")):
                    hard_fail = True

            if stretch_criteria["ranges"] or stretch_criteria["singles"]:
                if not stretch_values:
                    hard_fail = True
                else:
                    ok = False
                    for sval in stretch_values:
                        if any(start - 1.0 <= sval <= end + 1.0 for start, end in stretch_criteria["ranges"]):
                            ok = True
                            break
                        if any(abs(sval - single) <= 1.0 for single in stretch_criteria["singles"]):
                            ok = True
                            break
                    if ok:
                        score += 2.0
                    else:
                        hard_fail = True

            if packaging["types"]:
                pscore = 0.0
                for ptype in packaging["types"]:
                    if ptype == "carretel" and self._td_get(td, "Embalagem Carretel"):
                        pscore += 2.0
                    elif ptype == "enfesto" and self._td_get(td, "Embalagem Enfesto"):
                        pscore += 2.0
                    elif ptype == "disco" and self._td_get(td, "Embalagem Disco"):
                        pscore += 2.0
                if pscore == 0 and "embalagem" in query_text:
                    hard_fail = True
                score += pscore

            if packaging["tokens"]:
                token_hits = 0
                packed = packaging_blob.replace(" ", "")
                for token in packaging["tokens"]:
                    if token in packed:
                        token_hits += 1
                if token_hits:
                    score += 1.5 * token_hits
                elif packaging["types"]:
                    # Quando o usuário dá o token e o tipo de embalagem, trate como critério forte.
                    hard_fail = True

            # Relevância lexical complementar no texto técnico.
            tech_blob = " ".join(
                [
                    self._normalize_text(product.get("name") or ""),
                    self._normalize_text(product.get("category") or ""),
                    self._normalize_text(product.get("description_text") or ""),
                    line_text,
                    composition_text,
                    self._normalize_text(self._td_get(td, "Alongamento")),
                    packaging_blob,
                ]
            )
            overlap = sum(1 for term in query_terms if term in tech_blob)
            score += 0.35 * overlap

            if hard_fail:
                continue

            if strict_signals > 0 and score < 3.0:
                continue

            candidates.append((score, row))

        if not candidates:
            return []

        candidates.sort(key=lambda item: item[0], reverse=True)
        top_rows = [row for _, row in candidates[: max(1, int(limit))]]

        raw_results: List[Dict[str, Any]] = []
        for row in top_rows:
            raw_results.append(
                {
                    "id": row.get("id"),
                    "table": "products",
                    "description": row.get("description_text"),
                    "metadata": row,
                }
            )
        return self._validate_and_normalize_results(raw_results)

    def _is_elastic_query(self, query: str) -> bool:
        q = self._normalize_text(query)
        trigger_terms = (
            "elastico",
            "elastica",
            "elastodieno",
            "elastano",
            "lastex",
            "embutir",
            "lingerie",
            "cueca",
            "cuecas",
            "cos",
        )
        return any(term in q for term in trigger_terms)

    def _product_technical_data(self, product: Dict[str, Any]) -> Dict[str, Any]:
        td = product.get("technical_data")
        if isinstance(td, dict):
            return td
        return {}

    def _product_mm_values(self, product: Dict[str, Any]) -> List[float]:
        def _extract_mm_values(raw_value: Any) -> List[float]:
            values: List[float] = []
            text = self._normalize_text(raw_value)
            for mm_match in re.finditer(r"(\d+(?:[.,]\d+)?)\s*mm\b", text):
                try:
                    values.append(float(mm_match.group(1).replace(",", ".")))
                except ValueError:
                    continue
            return values

        values: List[float] = []
        td = self._product_technical_data(product)
        nominal_fields = [
            td.get("Largura nominal"),
            td.get("Largura"),
        ]
        for field in nominal_fields:
            values.extend(_extract_mm_values(field))

        # Usa largura mínima apenas quando não há largura nominal disponível.
        if not values:
            minima_fields = [
                td.get("Largura mínima"),
                td.get("Largura minima"),
            ]
            for field in minima_fields:
                values.extend(_extract_mm_values(field))
        return values

    def _product_name_numeric_values(self, product: Dict[str, Any]) -> List[float]:
        values: List[float] = []
        text = self._normalize_text(product.get("name") or "")
        if not text:
            return values

        for pair_match in re.finditer(r"\b(\d+(?:[.,]\d+)?)\s*/\s*(\d+(?:[.,]\d+)?)\b", text):
            for group in (pair_match.group(1), pair_match.group(2)):
                try:
                    values.append(float(group.replace(",", ".")))
                except ValueError:
                    continue
        for single_match in re.finditer(r"\b(\d+(?:[.,]\d+)?)\b", text):
            try:
                values.append(float(single_match.group(1).replace(",", ".")))
            except ValueError:
                continue
        return values

    def _width_match_quality(self, product: Dict[str, Any], requested_widths: List[float]) -> int:
        td = self._product_technical_data(product)

        def _extract_mm_values(raw_value: Any) -> List[float]:
            values: List[float] = []
            text = self._normalize_text(raw_value)
            for mm_match in re.finditer(r"(\d+(?:[.,]\d+)?)\s*mm\b", text):
                try:
                    values.append(float(mm_match.group(1).replace(",", ".")))
                except ValueError:
                    continue
            return values

        nominal_vals = _extract_mm_values(td.get("Largura nominal"))
        minima_vals = _extract_mm_values(td.get("Largura mínima") or td.get("Largura minima"))
        all_vals = self._product_mm_values(product)

        if any(abs(v - w) <= 0.05 for v in nominal_vals for w in requested_widths):
            return 0
        if any(abs(v - w) <= 0.05 for v in minima_vals for w in requested_widths):
            return 4
        if any(abs(v - w) <= 0.05 for v in all_vals for w in requested_widths):
            return 1
        return 3

    def _has_elastic_signal(self, product: Dict[str, Any]) -> bool:
        td = self._product_technical_data(product)
        name = self._normalize_text(product.get("name") or "")
        category = self._normalize_text(product.get("category") or "")
        line = self._normalize_text(td.get("Linha") or td.get("linha") or "")
        composition = self._normalize_text(td.get("Composição") or td.get("Composicao") or "")
        stretch = self._normalize_text(td.get("Alongamento") or "")

        text_blob = " ".join([name, category, line, composition, stretch])
        if "fitas de cetim" in line:
            return False
        if any(term in text_blob for term in ("elast", "embutir", "lastex", "elastodieno", "elastano")):
            return True

        # Fallback: alongamento > 0cm também sinaliza elasticidade.
        cm_match = re.search(r"(\d+(?:[.,]\d+)?)\s*cm\b", stretch)
        if cm_match:
            try:
                return float(cm_match.group(1).replace(",", ".")) > 0
            except ValueError:
                return False
        return False

    def _query_overlap_score(self, query_terms: List[str], product: Dict[str, Any]) -> int:
        td = self._product_technical_data(product)
        blob = " ".join(
            [
                self._normalize_text(product.get("name") or ""),
                self._normalize_text(product.get("category") or ""),
                self._normalize_text(product.get("description") or ""),
                self._normalize_text(product.get("description_text") or ""),
                self._normalize_text(td.get("Linha") or ""),
                self._normalize_text(td.get("Composição") or td.get("Composicao") or ""),
            ]
        )
        return sum(1 for term in query_terms if term in blob)

    def _is_cueca_query(self, query: str) -> bool:
        q = self._normalize_text(query)
        return any(term in q for term in ("cueca", "cuecas", "boxer", "boxers", "samba cancao", "sambacancao"))

    def _is_explicit_debrum_query(self, query: str) -> bool:
        q = self._normalize_text(query)
        trigger_terms = ("debrum", "vies", "vies dobravel", "sanduiche")
        return any(term in q for term in trigger_terms)

    def _apply_cueca_context_constraints(
        self,
        query: str,
        query_terms: List[str],
        products: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        if not products or not self._is_cueca_query(query):
            return products

        allow_debrum = self._is_explicit_debrum_query(query)
        ranked: List[tuple[float, Dict[str, Any]]] = []
        for product in products:
            td = self._product_technical_data(product)
            line = self._normalize_text(self._td_get(td, "Linha"))
            name = self._normalize_text(product.get("name") or "")
            category = self._normalize_text(product.get("category") or "")
            description = self._normalize_text(product.get("description") or product.get("description_text") or "")
            blob = " ".join([name, category, description, line])

            explicit_cueca_signal = any(
                term in blob for term in ("cueca", "cuecas", "boxer", "for man", "masculin", "jacquard")
            )
            if not allow_debrum and "debrum" in line and not explicit_cueca_signal:
                continue

            score = float(self._query_overlap_score(query_terms, product))
            if explicit_cueca_signal:
                score += 4.0
            if any(term in line for term in ("dominio publico", "embutir", "jacquard")):
                score += 2.0
            if "moda intima" in category:
                score += 1.0
            if any(term in line for term in ("alca", "bico", "fita", "fio")):
                score -= 2.0
            if "debrum" in line:
                if allow_debrum:
                    score += 1.0
                else:
                    score -= 3.0
            ranked.append((score, product))

        if not ranked:
            return products

        ranked.sort(key=lambda item: item[0], reverse=True)
        positive = [item for item in ranked if item[0] >= 0]
        if positive:
            return [item[1] for item in positive]
        return [item[1] for item in ranked]

    def _filter_products_by_query_constraints(self, query: str, products: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if not products:
            return products

        filtered = list(products)
        elastic_query = self._is_elastic_query(query)
        query_terms = self._extract_query_terms(query)
        requested_widths = self._extract_requested_widths_mm(query)

        if elastic_query:
            elastic_only = [p for p in filtered if self._has_elastic_signal(p)]
            if elastic_only:
                filtered = elastic_only

        filtered = self._apply_cueca_context_constraints(
            query=query,
            query_terms=query_terms,
            products=filtered,
        )

        if not requested_widths:
            return filtered

        def _closest_delta(widths: List[float], targets: List[float]) -> float:
            if not widths:
                return 999.0
            return min(abs(w - t) for w in widths for t in targets)

        exact: List[Dict[str, Any]] = []
        near: List[Dict[str, Any]] = []
        for product in filtered:
            mm_values = self._product_mm_values(product)
            name_values = self._product_name_numeric_values(product)
            if any(abs(mm - req) <= 0.05 for mm in mm_values for req in requested_widths):
                exact.append(product)
            elif (
                any(abs(mm - req) <= 1.0 for mm in mm_values for req in requested_widths)
                or any(abs(mm - req) <= 1.0 for mm in name_values for req in requested_widths)
            ):
                near.append(product)

        def _sort_key(product: Dict[str, Any]) -> tuple[int, float, int]:
            mm_values = self._product_mm_values(product)
            delta = _closest_delta(mm_values, requested_widths)
            overlap = self._query_overlap_score(query_terms, product)
            quality = self._width_match_quality(product, requested_widths)
            return (quality, delta, -overlap)

        exact.sort(key=_sort_key)
        near.sort(key=_sort_key)

        if exact:
            # Mantém precisão para consultas de largura, mas completa com candidatos próximos
            # quando só existe 1 match exato no catálogo.
            out = list(exact)
            if len(out) < 3:
                for candidate in near:
                    if candidate not in out:
                        out.append(candidate)
                    if len(out) >= 3:
                        break
            return out

        if near:
            return near

        return filtered

    def _supplement_width_candidates(self, query: str, requested_widths: List[float]) -> List[Dict[str, Any]]:
        if not requested_widths:
            return []

        elastic_query = self._is_elastic_query(query)
        terms: List[str] = []
        for width in requested_widths:
            rounded = int(round(width))
            terms.append(f"{rounded}mm")
            # Para consultas de elástico, inclui +1mm como alternativa comum de catálogo.
            if elastic_query:
                terms.append(f"{rounded + 1}mm")
        # Remove duplicados preservando ordem
        seen_terms = set()
        unique_terms: List[str] = []
        for term in terms:
            if term in seen_terms:
                continue
            unique_terms.append(term)
            seen_terms.add(term)

        raw_rows: List[Dict[str, Any]] = []
        for term in unique_terms:
            try:
                raw_rows.extend(self.retriever.keyword_search(term, "products", limit=12))
            except Exception:
                continue
            if elastic_query:
                try:
                    raw_rows.extend(self.retriever.keyword_search(f"embutir {term}", "products", limit=12))
                except Exception:
                    continue

        normalized = self._validate_and_normalize_results(raw_rows)
        if not normalized:
            return []

        dedup: List[Dict[str, Any]] = []
        seen_ids = set()
        for item in normalized:
            pid = item.get("id")
            if pid in seen_ids:
                continue
            dedup.append(item)
            seen_ids.add(pid)

        if elastic_query:
            elastic_only = [p for p in dedup if self._has_elastic_signal(p)]
            if elastic_only:
                dedup = elastic_only

        query_terms = self._extract_query_terms(query)

        def _rank_key(product: Dict[str, Any]) -> tuple[int, float, int]:
            mm_values = self._product_mm_values(product)
            name_values = self._product_name_numeric_values(product)
            all_values = mm_values + name_values
            if not all_values:
                return (2, 999.0, 0)
            delta = min(abs(v - w) for v in all_values for w in requested_widths)
            quality = self._width_match_quality(product, requested_widths)
            overlap = self._query_overlap_score(query_terms, product)
            return (quality, delta, -overlap)

        dedup.sort(key=_rank_key)
        return dedup[:12]

    def search_products_only(self, query: str) -> List[Dict[str, Any]]:
        """
        Use esta ferramenta para pesquisar EXCLUSIVAMENTE no catálogo de PRODUTOS.
        Ideal para quando o usuário pede por um tipo de aviamento, renda, elástico, etc.
        A consulta (query) deve ser uma string de busca otimizada.
        Exemplo: 'renda de algodão para vestido'.
        """
        logger.info(f"Tool 'search_products_only' called with query: '{query}'")
        try:
            out = self.tool_gateway.call("search_products_only", query=query)
            return self._coerce_tool_list_output(out)
        except Exception as e:
            logger.error(f"An error in 'search_products_only': {e}", exc_info=True)
            return [{"error": "Failed to retrieve products."}]

    def _search_products_only_local(self, query: str) -> List[Dict[str, Any]]:
        """Implementação local da busca exclusiva em produtos."""
        try:
            raw_results = self.hybrid_search.search(query=query, top_k=16, table_filter="products")
            normalized = self._validate_and_normalize_results(raw_results)

            structured = self._search_products_by_technical_criteria(query=query, limit=24)
            if structured:
                merged: List[Dict[str, Any]] = []
                seen_ids = set()
                for item in structured + normalized:
                    if not isinstance(item, dict):
                        continue
                    pid = item.get("id")
                    if pid in seen_ids:
                        continue
                    merged.append(item)
                    if pid is not None:
                        seen_ids.add(pid)
                normalized = merged

            requested_widths = self._extract_requested_widths_mm(query)
            if requested_widths:
                supplemental = self._supplement_width_candidates(query=query, requested_widths=requested_widths)
                if supplemental:
                    seen_ids = {item.get("id") for item in normalized if isinstance(item, dict)}
                    for item in supplemental:
                        if item.get("id") in seen_ids:
                            continue
                        normalized.append(item)
                        seen_ids.add(item.get("id"))
            filtered = self._filter_products_by_query_constraints(query=query, products=normalized)
            return filtered[:24]
        except Exception as e:
            logger.error(f"An error in '_search_products_only_local': {e}", exc_info=True)
            return [{"error": "Failed to retrieve products."}]

    def search_faqs_only(self, query: str) -> List[Dict[str, Any]]:
        """
        Use esta ferramenta para pesquisar EXCLUSIVAMENTE em FAQs canônicas.
        Ideal para perguntas informativas diretas (qualidade, composição, aplicação, manutenção) e políticas.
        Retorna pares pergunta/resposta curtos para basear a `explanation`.
        """
        logger.info(f"Tool 'search_faqs_only' called with query: '{query}'")
        try:
            out = self.tool_gateway.call("search_faqs_only", query=query)
            return self._coerce_tool_list_output(out)
        except Exception as e:
            logger.error(f"An error in 'search_faqs_only': {e}", exc_info=True)
            return [{"error": "Failed to retrieve FAQs."}]

    def _search_faqs_only_local(self, query: str) -> List[Dict[str, Any]]:
        """Implementação local da busca exclusiva em FAQs."""
        try:
            # Busca direta no retriever para a tabela 'faqs' (sem depender do HybridSearch)
            # 1) Vetorial
            try:
                from src.rag.embedding_service import generate_embedding  # import tardio evita ciclos
                emb = generate_embedding(query)
            except Exception:
                emb = None
            vector_results: List[Dict[str, Any]] = []
            if emb:
                vector_results = self.retriever.vector_search(query_embedding=emb, table_name="faqs", limit=4)

            # 2) Lexical
            keyword_results = self.retriever.keyword_search(query=query, table_name="faqs", limit=6)

            # 3) Fusão simples: prioriza vetorial e deduplica por (table,id)
            combined: List[Dict[str, Any]] = []
            seen = set()
            for row in vector_results + keyword_results:
                key = (row.get("table"), row.get("id"))
                if key in seen:
                    continue
                combined.append(row)
                seen.add(key)
                if len(combined) >= 4:
                    break

            return self._normalize_faq_results(combined)
        except Exception as e:
            logger.error(f"An error in '_search_faqs_only_local': {e}", exc_info=True)
            return [{"error": "Failed to retrieve FAQs."}]

    def search_blog_posts_only(self, query: str) -> List[Dict[str, Any]]:
        """
        Use esta ferramenta para pesquisar EXCLUSIVAMENTE em artigos de BLOG.
        Ideal para quando o usuário faz perguntas sobre tendências, dicas de costura,
        inspirações ou como usar um determinado material.
        A consulta (query) deve ser uma string de busca otimizada.
        Exemplo: 'dicas para lingerie de noiva'.
        """
        logger.info(f"Tool 'search_blog_posts_only' called with query: '{query}'")
        try:
            out = self.tool_gateway.call("search_blog_posts_only", query=query)
            return self._coerce_tool_list_output(out)
        except Exception as e:
            logger.error(f"An error in 'search_blog_posts_only': {e}", exc_info=True)
            return [{"error": "Failed to retrieve blog posts."}]

    def _search_blog_posts_only_local(self, query: str) -> List[Dict[str, Any]]:
        """Implementação local da busca exclusiva em blog posts."""
        try:
            raw_results = self.hybrid_search.search(query=query, top_k=2, table_filter="blog_posts")
            return self._validate_and_normalize_results(raw_results)
        except Exception as e:
            logger.error(f"An error in '_search_blog_posts_only_local': {e}", exc_info=True)
            return [{"error": "Failed to retrieve blog posts."}]

    def get_product_details(self, product_id: int) -> Dict[str, Any]:
        """
        Use esta ferramenta para obter detalhes específicos de um produto, como cores disponíveis,
        usando o ID do produto. Você deve usar esta ferramenta se o usuário perguntar sobre
        detalhes de um produto que já foi mencionado ou selecionado.
        Exemplo de product_id: 123.

        Args:
            product_id: The unique identifier of the product.
        """
        logger.info(f"Tool 'get_product_details' called with product_id: {product_id}")
        try:
            # A busca por palavra-chave com o ID exato é uma forma eficiente de obter o item
            results = self.retriever.keyword_search(query=str(product_id), table_name="products", limit=1)
            if results:
                return results[0]
            return {"error": f"Produto com ID {product_id} não encontrado."}
        except Exception as e:
            logger.error(f"An error occurred in 'get_product_details' tool: {e}")
            return {"error": "Falha ao buscar detalhes do produto."}

    def select_product(self, product_id: int | None = None, product_name: str | None = None) -> Dict[str, Any]:
        """
        Use esta ferramenta quando o usuário indicar explicitamente que selecionou, escolheu ou
        gostou de um produto específico. Isso armazena o produto no estado da conversa para
        ações futuras, como gerar uma prévia visual.

        A assinatura agora aceita product_id e product_name como opcionais para ser tolerante a
        seleções inferidas (quando o frontend envia apenas o nome) ou quando o LLM passar
        somente um dos parâmetros.

        Args:
            product_id: (Optional) The unique identifier of the selected product.
            product_name: (Optional) The name of the selected product.
        """
        logger.info(f"Tool 'select_product' called for product ID: {product_id}, Name: {product_name}")

        # Se tivermos apenas o ID, busque detalhes para obter o nome
        resolved_name = product_name
        if product_id is not None and not product_name:
            try:
                details = self.get_product_details(product_id)
                if isinstance(details, dict) and not details.get("error"):
                    resolved_name = details.get("name") or details.get("title") or resolved_name
            except Exception as e:
                logger.warning(f"Falha ao obter detalhes para product_id={product_id}: {e}")

        # Se não houver nem ID nem nome, retorne erro amigável
        if product_id is None and not resolved_name:
            return {"status": "error", "message": "Nenhum identificador nem nome do produto fornecido."}

        # Resposta de sucesso (o agente/orquestrador é responsável por atualizar o estado da sessão)
        return {
            "status": "success",
            "message": f"Produto '{resolved_name or product_name}' (ID: {product_id}) foi registrado como selecionado.",
        }

    def generate_product_preview(
        self,
        product_id: int,
        color: str,
        image_index: int | None = None,
        color_hex: Optional[str] = None,
        edit_instruction: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Use esta ferramenta quando o usuário pedir para 'ver como fica', 'gerar uma amostra',
        'aplicar a cor' ou qualquer instrução visual para um produto que JÁ ESTÁ SELECIONADO no contexto.
        Você deve especificar a cor desejada pelo usuário.

        Args:
            product_id: O ID do produto a ser visualizado.
            color: O nome da cor solicitada (ex: 'vermelho', 'branco', 'azul marinho').
        """
        logger.info(f"Tool 'generate_product_preview' called for product {product_id} in color '{color}'.")
        # Aqui, chamaríamos a lógica real de geração de imagem.
        # Por enquanto, vamos simular a geração retornando os dados para o modelo formatar.
        product_details = self.get_product_details(product_id)
        if not product_details or "error" in product_details:
            return {"error": f"Produto com ID {product_id} não encontrado."}

        # --- LÓGICA DE GERAÇÃO DE IMAGEM ATIVADA ---
        # Precisamos de uma imagem base para editar. Usaremos a primeira imagem do produto.
        image_urls = product_details.get("image_urls")
        if not image_urls or not isinstance(image_urls, list) or not image_urls[0]:
            return {"error": "Produto não possui uma imagem de referência para a edição."}

        # Seleciona imagem específica quando fornecida
        try:
            if image_index is not None and 0 <= int(image_index) < len(image_urls):
                base_image_url = image_urls[int(image_index)]
            else:
                base_image_url = image_urls[0]
        except Exception:
            base_image_url = image_urls[0]

        # Observação: moderação de imagens foi movida para o pipeline offline.

        # Descrição do produto para o prompt de edição
        product_description = product_details.get("description_text", product_details.get("name"))

        # Normaliza hex fornecido (pode vir sem '#')
        def _normalize_hex(value: Optional[str]) -> Optional[str]:
            if not value:
                return None
            raw = str(value).strip().lstrip("#")
            if len(raw) != 6:
                return None
            try:
                int(raw, 16)
            except ValueError:
                return None
            return f"#{raw.upper()}"

        normalized_hex = _normalize_hex(color_hex)
        if not normalized_hex:
            try:
                colors = product_details.get("colors")
                if isinstance(colors, list):
                    target = str(color or "").strip().lower()
                    for entry in colors:
                        if not isinstance(entry, dict):
                            continue
                        name = str(entry.get("name") or "").strip().lower()
                        if name == target:
                            normalized_hex = _normalize_hex(entry.get("hex"))
                            if normalized_hex:
                                break
            except Exception:
                normalized_hex = None

        # Log amigável para diagnósticos de fidelidade de cor
        try:
            logger.info(
                "[PREVIEW] product_id=%s color='%s' normalized_hex=%s image_index=%s",
                product_id,
                color,
                normalized_hex,
                image_index,
            )
        except Exception:
            pass

        # Instrução de edição (usa o texto customizado quando disponível)
        color_clause = f" (hex {normalized_hex})" if normalized_hex else ""
        instruction_text = edit_instruction or (
            f"Aplique a cor '{color}'{color_clause} SOMENTE no material do produto, preservando textura, brilho, sombras e costuras. "
            "Não altere o fundo nem a forma do item. Faça uma substituição de cor realista mantendo detalhes."
        )

        try:
            # Chamada real ao ImageProcessor
            generated_image = self.image_processor.generate_preview(
                base_image_url=base_image_url,
                edit_instruction=instruction_text,
                product_description=product_description,
                color_hex=normalized_hex,
                color_name=color,
            )
            # Convertemos a imagem gerada para base64 para embutir no HTML
            base64_image = image_to_base64_string(generated_image)
        except Exception as e:
            logger.error(f"Erro ao gerar a prévia da imagem: {e}")
            return {"error": "Ocorreu um erro ao tentar gerar a prévia visual."}

        # We return the base64 string in a special key that the orchestrator will handle.
        # The main 'result' for the LLM is just a confirmation.
        return {
            "status": "success",
            "message": f"Prévia para a cor {color} gerada.",
            "_generated_image_base64": base64_image,  # Special key for the orchestrator
        }

    def close(self) -> None:
        """
        Fecha recursos utilizados pelas ferramentas, delegando para componentes que
        implementam `close()` (HybridSearch, Retriever, ImageProcessor).
        Isso evita warnings de lint/IDE e garante liberação de conexões.
        """
        # Fecha HybridSearch se disponível
        try:
            if hasattr(self, "hybrid_search") and getattr(self.hybrid_search, "close", None):
                self.hybrid_search.close()
        except Exception:
            pass

        # Fecha Retriever se disponível
        try:
            if hasattr(self, "retriever") and getattr(self.retriever, "close", None):
                self.retriever.close()
        except Exception:
            pass

        # Fecha ImageProcessor se disponível
        try:
            if hasattr(self, "image_processor") and getattr(self.image_processor, "close", None):
                self.image_processor.close()
        except Exception:
            pass
