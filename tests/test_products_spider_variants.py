import os
import sys

from scrapy.http import HtmlResponse, Request

project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, project_root)

from src.trama_vision.scraping.zanotti_scraper.zanotti_scraper.spiders.products_spider import ProductsSpider


def _build_response(url: str, html: str) -> HtmlResponse:
    request = Request(url=url)
    return HtmlResponse(url=url, request=request, body=html.encode("utf-8"), encoding="utf-8")


def test_parse_product_details_keeps_all_measure_variants():
    html = """
    <html>
      <body>
        <h1 class="banner-produto-title">Jaraguá</h1>
        <div class="banner-produto-breadcrumb">
          <a href="/">Home</a>
          <a href="/linha/embutir/">Embutir</a>
        </div>

        <div class="produto-galeria">
          <a href="https://cdn.example/img-1.png"></a>
          <a href="https://cdn.example/img-2.png"></a>
        </div>

        <div>
          <a data-slick=".slick-largura" data-togo="0" class="button button--primary button--small mb-2">3mm</a>
          <a data-slick=".slick-largura" data-togo="1" class="button button--primary button--small mb-2">5mm</a>
        </div>

        <div class="slick-largura">
          <div>
            <div class="content-white mb-4">
              <p class="primary-color _600 text-uppercase mb-2">Largura nominal</p>
              <p>3mm</p>
            </div>
            <div class="content-white mb-4">
              <p class="primary-color _600 text-uppercase mb-2">Largura mínima</p>
              3mm
            </div>
            <div class="content-white mb-4">
              <p class="primary-color _600 text-uppercase mb-2">Alongamento</p>
              27 a 28 cm
            </div>
          </div>
          <div>
            <div class="content-white mb-4">
              <p class="primary-color _600 text-uppercase mb-2">Largura nominal</p>
              <p>5mm</p>
            </div>
            <div class="content-white mb-4">
              <p class="primary-color _600 text-uppercase mb-2">Largura mínima</p>
              5mm
            </div>
            <div class="content-white mb-4">
              <p class="primary-color _600 text-uppercase mb-2">Alongamento</p>
              29 a 30 cm
            </div>
          </div>
        </div>
      </body>
    </html>
    """

    spider = ProductsSpider()
    response = _build_response("https://zanotti.com.br/produto/jaragua/", html)
    item = list(spider.parse_product_details(response))[0]

    assert item["name"] == "Jaraguá"
    assert item["category"] == "Embutir"

    technical_data = item["technical_data"]
    assert technical_data["Largura nominal"] == "3mm / 5mm"
    assert technical_data["Largura mínima"] == "3mm / 5mm"
    assert technical_data["Medidas disponíveis"] == "3mm / 5mm"

    by_measure = technical_data["Características por medida"]
    assert by_measure["3mm"]["Alongamento"] == "27 a 28 cm"
    assert by_measure["5mm"]["Alongamento"] == "29 a 30 cm"

    description_text = item["description_text"]
    assert "Características por medida:" in description_text
    assert "3mm ->" in description_text
    assert "5mm ->" in description_text
