from hmac import compare_digest
from io import BytesIO
from typing import Any, Optional, List, Dict
from contextlib import asynccontextmanager
import uuid
import json
import html

from fastapi.middleware.cors import CORSMiddleware
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse, RedirectResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import base64

from PIL import Image
from src.agent.langchain_agent import LangChainAgent
from src.utils.logger import get_logger
from src.vision.image_processor import ImageProcessor
from src.agent.session_manager import session_manager
from src.rag.db_manager import close_pools, get_db_connection
from src.config.settings import get_settings
from src.config.provider_policy import validate_runtime_provider_policy
from src.config.tool_connector_policy import validate_runtime_tool_connector_policy
from src.clientes import ensure_clientes_table, get_cliente_by_cnpj, upsert_cliente
from src.compras import ensure_compras_table, list_compras_by_cnpj
from src.produtos import list_categories, list_products_by_category, get_product_by_id
from src.blog import list_blog_posts_for_product


class HealthCheck(BaseModel):
    """Modelo de resposta para o health check."""

    status: str = "OK"


class ChatRequest(BaseModel):
    """Modelo de entrada para o endpoint de chat."""

    text: str
    session_id: Optional[str] = None


class ChatResponse(BaseModel):
    """Modelo de saída para o endpoint de chat."""

    # Modificado para enviar a estrutura completa para o frontend
    content: Any
    session_id: str


class SelectProductRequest(BaseModel):
    """Modelo de entrada para seleção de produto via frontend."""

    session_id: str
    product_id: Optional[int] = None
    product_name: Optional[str] = None
    image_index: Optional[int] = None


class ClientCheckRequest(BaseModel):
    """Modelo de entrada para verificar se o cliente existe."""

    cnpj: str


class ClientCheckResponse(BaseModel):
    """Resposta ao validar um CNPJ no onboarding."""

    exists: bool
    session_id: Optional[str] = None
    cliente: Optional[Dict[str, Any]] = None
    purchases: Optional[List[Dict[str, Any]]] = None


class ClientRegisterRequest(BaseModel):
    """Modelo de cadastro rápido de cliente fictício."""

    cnpj: str
    contato_nome: str
    contato_telefone: str
    contato_ramal: Optional[str] = None
    razao_social: Optional[str] = None
    nome_fantasia: Optional[str] = None
    segmento: Optional[str] = None
    porte: Optional[str] = None
    observacoes: Optional[str] = None


class ClientRegisterResponse(BaseModel):
    """Resposta após criar/atualizar um cliente fictício."""

    session_id: str
    cliente: Dict[str, Any]


class PurchasesRequest(BaseModel):
    """Consulta compras do cliente associado à sessão."""

    session_id: str
    limit: Optional[int] = 5


class PurchasesResponse(BaseModel):
    purchases: List[Dict[str, Any]]


class CategoryListResponse(BaseModel):
    categories: List[str]


class CategoryProductsRequest(BaseModel):
    session_id: Optional[str] = None
    category: str
    limit: Optional[int] = 8


class CategoryProductsResponse(BaseModel):
    category: str
    products: List[Dict[str, Any]]


class ProductInsightsRequest(BaseModel):
    session_id: str
    product_id: Optional[int] = None
    include_blog: bool = True
    blog_limit: Optional[int] = 3


class ProductInsightsResponse(BaseModel):
    product: Dict[str, Any]
    message: str
    blog_posts: List[Dict[str, Any]]


logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Gerencia inicialização e finalização da aplicação."""
    settings = get_settings()
    validate_runtime_provider_policy(
        openai_chat_model=settings.OPENAI_CHAT_MODEL,
        openai_chat_friendly_model=settings.OPENAI_CHAT_FRIENDLY_MODEL,
        openai_embedding_model=settings.OPENAI_EMBEDDING_MODEL,
        gemini_image_edit_model=settings.GEMINI_IMAGE_EDIT_MODEL,
    )
    validate_runtime_tool_connector_policy(
        connector_mode=settings.TOOL_CONNECTOR_MODE,
        mcp_proxy_url=settings.MCP_PROXY_URL,
    )
    if settings.API_AUTH_ENABLED and not (settings.API_AUTH_TOKEN or "").strip():
        raise RuntimeError("API_AUTH_ENABLED=true exige API_AUTH_TOKEN definido no ambiente.")

    try:
        yield
    finally:
        try:
            agent = getattr(app.state, "agent", None)
            if agent:
                agent.close()
        except Exception:
            logger.warning("Falha ao encerrar agente no shutdown.", exc_info=True)
        close_pools()


app = FastAPI(
    title="Trama-Vision API",
    description="API para o assistente de IA multimodal da Zanotti.",
    version="0.1.0",
    lifespan=lifespan,
)

# Configuração do CORS para permitir requisições do front-end
settings = get_settings()
origins = settings.parsed_cors_origins()

app.add_middleware(
    CORSMiddleware, allow_origins=origins, allow_credentials=True, allow_methods=["*"], allow_headers=["*"]
)

# Servir arquivos estáticos (frontend)
app.mount("/static", StaticFiles(directory="src/api/static"), name="static")

_PUBLIC_PATHS = {"/", "/health"}
_PUBLIC_PREFIXES = ("/static/",)


def _is_public_path(path: str) -> bool:
    return path in _PUBLIC_PATHS or any(path.startswith(prefix) for prefix in _PUBLIC_PREFIXES)


def _apply_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Cache-Control", "no-store")
    return response


@app.middleware("http")
async def api_key_auth_middleware(request: Request, call_next):
    current_settings = get_settings()
    if request.method == "OPTIONS" or _is_public_path(request.url.path):
        return _apply_security_headers(await call_next(request))

    if not current_settings.API_AUTH_ENABLED:
        return _apply_security_headers(await call_next(request))

    expected_token = (current_settings.API_AUTH_TOKEN or "").strip()
    provided_token = (request.headers.get("X-API-Key") or "").strip()
    if not expected_token or not compare_digest(provided_token, expected_token):
        return _apply_security_headers(JSONResponse(status_code=401, content={"detail": "Não autorizado."}))

    return _apply_security_headers(await call_next(request))

def get_image_processor() -> ImageProcessor:
    # Reaproveita o ImageProcessor já inicializado pelo agente, evitando duplicação.
    agent = getattr(app.state, "agent", None)
    if agent and getattr(agent, "product_tools_instance", None):
        processor = getattr(agent.product_tools_instance, "image_processor", None)
        if processor:
            return processor
    if not hasattr(app.state, "image_processor"):
        app.state.image_processor = ImageProcessor()
    return app.state.image_processor


def get_agent() -> LangChainAgent:
    if not hasattr(app.state, "agent"):
        app.state.agent = LangChainAgent()
    return app.state.agent


@app.get("/health", response_model=HealthCheck, tags=["Status"])
def health_check():
    """Verifica se a API está operacional."""
    return HealthCheck(status="OK")


@app.get("/", include_in_schema=False)
async def read_index():
    """Redireciona para a página do chat estático."""
    return RedirectResponse(url="/static/chat.html")


def _mask(val: str | None) -> str:
    if not val:
        return "ausente"
    s = str(val)
    if len(s) <= 4:
        return "definida (****)"
    return f"definida (****{s[-4:]})"


@app.get("/config", response_class=HTMLResponse, include_in_schema=False)
async def config_page():
    """
    Página de diagnóstico simples de variáveis de ambiente e status do DB.
    Disponível apenas quando explicitamente habilitada.
    """
    settings = get_settings()
    if not settings.ENABLE_CONFIG_ENDPOINT:
        raise HTTPException(status_code=404)
    if settings.APP_ENV.lower() == "production":
        raise HTTPException(status_code=404)

    # Teste rápido de conexão com DB (opcional, seguro)
    db_status = "não testado"
    try:
        conn = get_db_connection()
        if conn:
            try:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1;")
                db_status = "ok"
            finally:
                conn.close()
        else:
            db_status = "falhou (sem conexão)"
    except Exception:  # noqa: BLE001
        logger.warning("Falha no teste rápido de conexão com DB em /config.", exc_info=True)
        db_status = "falhou"

    try:
        agent = get_agent()
        hs = getattr(getattr(agent, "product_tools_instance", None), "hybrid_search", None)
        retriever_debug = getattr(getattr(hs, "retriever", None), "debug_info", {}) or {}
        last_opt_q = getattr(agent, "last_optimized_query", "") or "(vazia)"
    except Exception:
        retriever_debug = {}
        last_opt_q = "(indisponível)"

    html = f"""
    <html>
      <head><title>Config - Trama-Vision</title></head>
      <body style='font-family: sans-serif; padding: 16px;'>
        <h2>Diagnóstico de Configuração</h2>
        <ul>
          <li>APP_ENV: <b>{settings.APP_ENV}</b></li>
          <li>DEBUG: <b>{settings.DEBUG}</b></li>
          <li>OPENAI_API_KEY: <b>{_mask(settings.OPENAI_API_KEY)}</b></li>
          <li>OPENAI_CHAT_MODEL: <b>{html.escape(settings.OPENAI_CHAT_MODEL)}</b></li>
          <li>OPENAI_CHAT_FRIENDLY_MODEL: <b>{html.escape(settings.OPENAI_CHAT_FRIENDLY_MODEL)}</b></li>
          <li>OPENAI_EMBEDDING_MODEL: <b>{html.escape(settings.OPENAI_EMBEDDING_MODEL)}</b></li>
          <li>OPENAI_UTILITY_MODEL: <b>{html.escape(settings.OPENAI_UTILITY_MODEL)}</b></li>
          <li>OPENAI_VISION_MODERATION_MODEL: <b>{html.escape(settings.OPENAI_VISION_MODERATION_MODEL)}</b></li>
          <li>GOOGLE_IMAGE_API_KEY: <b>{_mask(settings.GOOGLE_IMAGE_API_KEY)}</b></li>
          <li>GEMINI_IMAGE_EDIT_MODEL: <b>{html.escape(settings.GEMINI_IMAGE_EDIT_MODEL)}</b></li>
          <li>OBSERVABILITY_ENABLED: <b>{settings.OBSERVABILITY_ENABLED}</b></li>
          <li>TRACE_SLOW_THRESHOLD_MS: <b>{settings.TRACE_SLOW_THRESHOLD_MS}</b></li>
          <li>TOOL_CONNECTOR_MODE: <b>{html.escape(settings.TOOL_CONNECTOR_MODE)}</b></li>
          <li>MCP_PROXY_URL: <b>{html.escape(settings.MCP_PROXY_URL or "(ausente)")}</b></li>
          <li>MCP_PROXY_AUTH_TOKEN: <b>{_mask(settings.MCP_PROXY_AUTH_TOKEN)}</b></li>
          <li>DB_HOST: <b>{settings.DB_HOST}</b></li>
          <li>DB_PORT: <b>{settings.DB_PORT}</b></li>
          <li>DB_NAME: <b>{settings.DB_NAME}</b></li>
          <li>DB_USER: <b>{settings.DB_USER}</b></li>
          <li>DB (teste rápido): <b>{db_status}</b></li>
        </ul>
        <h3>Debug do Otimizador</h3>
        <pre style='background:#f6f8fa;padding:8px;border-radius:6px'>
Última query otimizada: {last_opt_q}
        </pre>
        <h3>Debug da Busca (Retriever)</h3>
        <pre style='background:#f6f8fa;padding:8px;border-radius:6px'>
{retriever_debug}
        </pre>
        <p style='color:#666'>Obs.: segredos são mascarados. Esta rota não aparece em produção.</p>
      </body>
    </html>
    """
    return HTMLResponse(content=html)


@app.post("/chat", response_model=ChatResponse, tags=["Chat"])
async def chat_endpoint(
    request: ChatRequest,
    agent: LangChainAgent = Depends(get_agent),
):
    """Recebe uma mensagem do usuário e retorna a resposta do agente."""
    session_id = request.session_id or str(uuid.uuid4())
    logger.info("Requisição para /chat recebida. session_id=%s text_len=%s", session_id, len(request.text or ""))

    try:
        structured_response = await agent.process_query(query=request.text, session_id=session_id)

        # Retorna a resposta estruturada completa como JSON.
        # O frontend será responsável pela renderização.
        # A resposta da API agora é o próprio objeto, não aninhado em 'content'.
        # Isso simplifica o acesso no frontend.
        # O Pydantic vai garantir que a resposta siga o schema de ChatResponse.
        return ChatResponse(content=structured_response, session_id=session_id)

    except Exception as e:
        logger.error(f"Erro no endpoint /chat: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Erro interno ao processar a requisição.")


@app.post("/select-product", tags=["Chat"])
async def select_product_endpoint(
    request: SelectProductRequest,
    agent: LangChainAgent = Depends(get_agent),
):
    """
    Endpoint usado pelo frontend para registrar a seleção de um produto.
    Recebe session_id e opcionalmente product_id e/ou product_name.
    Atualiza o estado da sessão (session_manager) com o produto selecionado.
    """
    session_id = request.session_id
    state = session_manager.get_session(session_id)
    if not state:
        raise HTTPException(status_code=404, detail="Sessão não encontrada.")

    # Chama a ferramenta para lógica de seleção (tolerante a parâmetros opcionais)
    result = agent.product_tools_instance.select_product(request.product_id, request.product_name)

    # Resolve detalhes completos quando possível (se product_id presente)
    selected_details = None
    if request.product_id is not None:
        try:
            details = agent.product_tools_instance.get_product_details(request.product_id)
            if isinstance(details, dict) and not details.get("error"):
                selected_details = details
                if request.image_index is not None:
                    selected_details["selected_image_index"] = request.image_index
            else:
                # fallback parcial
                selected_details = {"id": request.product_id, "name": request.product_name}
                if request.image_index is not None:
                    selected_details["selected_image_index"] = request.image_index
        except Exception:
            selected_details = {"id": request.product_id, "name": request.product_name}
    else:
        # Sem ID, tentamos resolver pelo nome usando search_products (quando possível)
        # Inicialmente armazenamos uma versão parcial; se conseguirmos resolver para um produto com id,
        # substituímos selected_details pelo registro completo retornado pelo search_products.
        selected_details = {"id": None, "name": request.product_name}
        if request.product_name:
            try:
                results = agent.product_tools_instance.search_products(request.product_name)
                # results é uma lista de produtos validados; tentamos escolher um correspondente
                if isinstance(results, list) and results:
                    # Procura por correspondência exata no campo 'name' (case-insensitive)
                    match = None
                    for r in results:
                        if r.get("name") and r.get("name").strip().lower() == request.product_name.strip().lower():
                            match = r
                            break
                    chosen = match or results[0]
                    # Coerce id to int when possible and normalize fields
                    try:
                        raw_id = chosen.get("id")
                        coerced_id = int(raw_id) if raw_id is not None else None
                    except Exception:
                        coerced_id = None
                    chosen["id"] = coerced_id
                    # Normalize description field
                    if not chosen.get("description"):
                        chosen["description"] = chosen.get("description_text") or chosen.get("name")
                    selected_details = chosen
            except Exception as e:
                logger.warning(f"Não foi possível resolver product_name='{request.product_name}': {e}")

    # Atualiza estado da sessão
    state.selected_product = selected_details
    session_manager.update_session(session_id, state)

    return {"status": result.get("status", "success"), "message": result.get("message", "Produto selecionado.")}


@app.post("/clients/check", response_model=ClientCheckResponse, tags=["Clientes"])
async def client_check(request: ClientCheckRequest) -> ClientCheckResponse:
    """Verifica se o CNPJ informado já possui cadastro e inicia a sessão."""
    try:
        ensure_clientes_table()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Não foi possível garantir tabela de clientes antes do check: %s", exc)

    cliente = get_cliente_by_cnpj(request.cnpj)
    if not cliente:
        return ClientCheckResponse(exists=False)

    state = session_manager.get_or_create_session()
    state.cliente = cliente
    # busca compras recentes para enriquecer abertura
    try:
        purchases = list_compras_by_cnpj(request.cnpj, limit=5)
    except Exception:
        purchases = []
    state.recent_purchases = purchases
    session_manager.update_session(state.session_id, state)

    return ClientCheckResponse(exists=True, session_id=state.session_id, cliente=cliente, purchases=purchases)


@app.post("/clients/register", response_model=ClientRegisterResponse, tags=["Clientes"])
async def client_register(request: ClientRegisterRequest) -> ClientRegisterResponse:
    """Cadastra um cliente fictício e inicia a sessão correspondente."""
    try:
        ensure_clientes_table()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Não foi possível garantir tabela de clientes antes do cadastro: %s", exc)

    contato_nome = request.contato_nome.strip()
    contato_telefone = request.contato_telefone.strip()
    contato_ramal = (request.contato_ramal or "").strip() or None

    if not contato_nome:
        raise HTTPException(status_code=400, detail="Nome do contato é obrigatório.")
    if not contato_telefone:
        raise HTTPException(status_code=400, detail="Telefone de contato é obrigatório.")

    try:
        cliente = upsert_cliente(
            cnpj=request.cnpj,
            razao_social=(request.razao_social or "").strip() or None,
            nome_fantasia=(request.nome_fantasia or "").strip() or None,
            segmento=(request.segmento or "").strip() or None,
            porte=(request.porte or "").strip() or None,
            observacoes=(request.observacoes or "").strip() or None,
            contato_nome=contato_nome,
            contato_telefone=contato_telefone,
            contato_ramal=contato_ramal,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        logger.exception("Falha ao cadastrar cliente fictício: %s", exc)
        raise HTTPException(status_code=500, detail="Não foi possível cadastrar o cliente no momento.")

    state = session_manager.get_or_create_session()
    state.cliente = cliente
    session_manager.update_session(state.session_id, state)

    return ClientRegisterResponse(session_id=state.session_id, cliente=cliente)


@app.post("/clients/purchases", response_model=PurchasesResponse, tags=["Clientes"])
async def client_purchases(request: PurchasesRequest) -> PurchasesResponse:
    """Retorna compras recentes do cliente vinculado à sessão informada."""
    state = session_manager.get_session(request.session_id)
    if not state or not state.cliente:
        raise HTTPException(status_code=404, detail="Sessão ou cliente não encontrado.")
    cnpj = state.cliente.get("cnpj")
    if not cnpj:
        raise HTTPException(status_code=400, detail="Cliente da sessão não possui CNPJ.")
    try:
        rows = list_compras_by_cnpj(cnpj, limit=int(request.limit or 5))
    except Exception as exc:  # noqa: BLE001
        logger.exception("Falha ao consultar compras: %s", exc)
        raise HTTPException(status_code=500, detail="Não foi possível consultar compras.")
    return PurchasesResponse(purchases=rows)


@app.get("/products/categories", response_model=CategoryListResponse, tags=["Produtos"])
async def product_categories(limit: int = 30) -> CategoryListResponse:
    try:
        categories = list_categories(limit=limit)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Falha ao listar categorias: %s", exc)
        raise HTTPException(status_code=500, detail="Não foi possível listar categorias")
    return CategoryListResponse(categories=categories)


@app.post("/products/by-category", response_model=CategoryProductsResponse, tags=["Produtos"])
async def products_by_category(request: CategoryProductsRequest) -> CategoryProductsResponse:
    category = (request.category or "").strip()
    if not category:
        raise HTTPException(status_code=400, detail="Categoria é obrigatória.")

    try:
        products = list_products_by_category(category, limit=int(request.limit or 8))
    except Exception as exc:  # noqa: BLE001
        logger.exception("Falha ao buscar produtos da categoria %s: %s", category, exc)
        raise HTTPException(status_code=500, detail="Não foi possível buscar produtos da categoria informada.")

    # Atualiza sessão com a última categoria explorada (opcional, somente quando session_id presente)
    if request.session_id:
        state = session_manager.get_session(request.session_id)
        if state:
            try:
                state.last_viewed_category = category
                session_manager.update_session(state.session_id, state)
            except Exception:
                logger.debug("Não foi possível atualizar estado com categoria visualizada.")

    return CategoryProductsResponse(category=category, products=products)


def _build_product_insight_message(product: Dict[str, Any]) -> str:
    name = product.get("name") or product.get("title") or "o produto selecionado"
    category = product.get("category") or "linha Zanotti"
    description = product.get("description_text") or product.get("description") or ""

    technical_data = product.get("technical_data") if isinstance(product.get("technical_data"), dict) else {}
    highlights: list[str] = []
    preferred_keys = [
        "Largura nominal",
        "Largura mínima",
        "Composição",
        "Alongamento",
        "Embalagem",
    ]
    for key in preferred_keys:
        value = technical_data.get(key)
        if value:
            key_lower = key[0].lower() + key[1:]
            highlights.append(f"{key_lower}: {value}")

    if not highlights and technical_data:
        for idx, (key, value) in enumerate(technical_data.items()):
            if idx >= 5:
                break
            highlights.append(f"{key.lower()}: {value}")

    technical_sentence = " ".join(highlights)

    if description and technical_sentence:
        body = f"{description} {technical_sentence}"
    elif description:
        body = description
    elif technical_sentence:
        body = technical_sentence
    else:
        body = "Este item faz parte da nossa linha premium de aviamentos Zanotti."

    intro = f"<p>Aqui estão os detalhes sobre o produto {html.escape(name)}.</p>"
    detail = f"<p>O {html.escape(name)} é um item da categoria de {html.escape(category.lower())}. {html.escape(body)}</p>"
    outro = "<p>Quer mais algum detalhe ou gostaria de testar este produto numa imagem?</p>"
    return intro + detail + outro


@app.post("/products/insights", response_model=ProductInsightsResponse, tags=["Produtos"])
async def product_insights(request: ProductInsightsRequest) -> ProductInsightsResponse:
    if not request.session_id:
        raise HTTPException(status_code=400, detail="session_id é obrigatório.")

    state = session_manager.get_session(request.session_id)
    if not state:
        raise HTTPException(status_code=404, detail="Sessão não encontrada.")

    product_id: Optional[int] = request.product_id
    if product_id is None and state.selected_product:
        try:
            product_id = int(state.selected_product.get("id"))
        except Exception:
            product_id = None

    if product_id is None:
        raise HTTPException(status_code=400, detail="Nenhum produto selecionado na sessão.")

    details = state.selected_product if isinstance(state.selected_product, dict) else {}
    try:
        fetched = get_product_by_id(product_id)
        if isinstance(fetched, dict):
            details = fetched
    except Exception as exc:  # noqa: BLE001
        logger.warning("Falha ao recuperar detalhes do produto %s: %s", product_id, exc)

    if not details:
        raise HTTPException(status_code=404, detail="Não foi possível obter detalhes do produto informado.")

    try:
        state.selected_product = details
        session_manager.update_session(state.session_id, state)
    except Exception:
        pass

    message = _build_product_insight_message(details)

    blogs: List[Dict[str, Any]] = []
    if request.include_blog:
        try:
            blogs = list_blog_posts_for_product(product_id, limit=int(request.blog_limit or 3))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Falha ao listar posts do blog para produto %s: %s", product_id, exc)

    return ProductInsightsResponse(product=details, message=message, blog_posts=blogs)


class ProductPreviewRequest(BaseModel):
    session_id: str
    color: Optional[str] = None
    edit_instruction: Optional[str] = None
    hex: Optional[str] = None
    image_index: Optional[int] = None


@app.post("/product-preview", tags=["Vision"])
async def product_preview(
    req: ProductPreviewRequest,
    agent: LangChainAgent = Depends(get_agent),
):
    """Gera uma prévia usando a imagem do produto selecionado (por índice)."""
    state = session_manager.get_session(req.session_id)
    if not state or not state.selected_product or not state.selected_product.get("id"):
        raise HTTPException(status_code=404, detail="Nenhum produto selecionado nesta sessão.")

    product_id = int(state.selected_product["id"])  # seguro pois checamos acima
    image_index = req.image_index if req.image_index is not None else state.selected_product.get("selected_image_index")
    color = req.color or "branco"
    hexcode = (req.hex or "").strip()
    color_clause = f" (hex {hexcode})" if hexcode else ""
    edit_instruction = req.edit_instruction or (
        f"Aplique a cor '{color}'{color_clause} SOMENTE no material do produto, preservando textura, brilho, sombras e costuras. "
        "Não altere o fundo, nem a forma do item. Faça uma substituição de cor realista mantendo detalhes."
    )

    result = agent.product_tools_instance.generate_product_preview(
        product_id=product_id,
        color=color,
        image_index=image_index,
        color_hex=hexcode or None,
        edit_instruction=edit_instruction,
    )
    if not isinstance(result, dict) or result.get("status") != "success":
        raise HTTPException(status_code=500, detail=result.get("error", "Falha ao gerar prévia."))

    b64 = result.get("_generated_image_base64")
    if not b64:
        raise HTTPException(status_code=500, detail="Prévia não retornou imagem.")
    try:
        img_bytes = base64.b64decode(b64)
    except Exception as e:
        logger.error("Falha ao decodificar imagem base64: %s", e)
        raise HTTPException(status_code=500, detail="Falha ao decodificar imagem gerada.")

    return StreamingResponse(BytesIO(img_bytes), media_type="image/png")


@app.post("/generate-preview", tags=["Vision"])
async def generate_preview(
    image: UploadFile = File(..., description="Imagem original enviada pelo usuário."),
    edit_instruction: str = Form(
        ...,
        description="Instrução de edição em linguagem natural (ex: 'troque o elástico da cintura').",
    ),
    session_id: str = Form(..., description="ID da sessão de chat para recuperar o produto selecionado."),
    color: str | None = Form(None, description="Nome da cor selecionada (opcional, ex.: 'eros')."),
    hex: str | None = Form(None, description="Hex da cor selecionada (opcional, ex.: '#BE185A')."),
    agent: LangChainAgent = Depends(get_agent),
    image_processor: ImageProcessor = Depends(get_image_processor),
):
    """Recebe uma imagem e instruções em texto para gerar uma prévia visual."""

    try:
        image_bytes = await image.read()

        # Busca o produto selecionado no estado da sessão
        state = session_manager.get_session(session_id)
        if not state or not state.selected_product:
            raise HTTPException(
                status_code=404,
                detail="Nenhum produto selecionado nesta sessão. Por favor, selecione um produto no chat primeiro.",
            )

        # Usa a descrição do produto armazenado no estado
        product_description = state.selected_product.get("description", "aviamento selecionado")

        reference_url: Optional[str] = None
        image_candidates = state.selected_product.get("image_urls")
        images_list: List[str] = []
        if isinstance(image_candidates, list):
            images_list = [img for img in image_candidates if isinstance(img, str) and img]
        elif isinstance(image_candidates, str):
            try:
                parsed = json.loads(image_candidates)
                if isinstance(parsed, list):
                    images_list = [img for img in parsed if isinstance(img, str) and img]
                elif image_candidates:
                    images_list = [image_candidates]
            except json.JSONDecodeError:
                images_list = [image_candidates]

        if not images_list:
            fallback_image = state.selected_product.get("featured_image_url")
            if isinstance(fallback_image, str) and fallback_image:
                images_list = [fallback_image]

        if images_list:
            chosen_index = state.selected_product.get("selected_image_index")
            try:
                idx = int(chosen_index) if chosen_index is not None else 0
            except (TypeError, ValueError):
                idx = 0
            if idx < 0 or idx >= len(images_list):
                idx = 0
            reference_url = images_list[idx]

        # Log auxiliar de fidelidade (cor e instrução)
        try:
            logger.info("Solicitando geração de prévia com instrução='%s', color=%s, hex=%s", edit_instruction, color, hex)
        except Exception:
            pass

        preview_image: Image.Image = image_processor.generate_preview(
            edit_instruction=edit_instruction,
            product_description=product_description,
            image_bytes=image_bytes,  # Passa os bytes da imagem diretamente
            color_hex=hex,
            color_name=color,
            reference_image_url=reference_url,
        )

        # Salva a imagem em um buffer de memória para ser enviada na resposta
        img_byte_arr = BytesIO()
        preview_image.save(img_byte_arr, format="PNG")
        img_byte_arr.seek(0)

        return StreamingResponse(img_byte_arr, media_type="image/png")

    except Exception as e:
        # Usa o logger para manter a consistência e capturar o traceback completo
        logger.error(f"Erro ao gerar prévia da imagem: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Erro interno do servidor: {e}")
