#!/usr/bin/env python3
"""
seo_crawler.py
==================

Este script Python realiza uma auditoria técnica de SEO em um site, analisando
todas as páginas internas a partir de uma URL de origem. Ele rastreia links
internos, recupera o HTML de cada página e extrai métricas importantes de SEO,
incluindo título, meta descrição, tags H1–H6, imagens sem texto alternativo,
links internos/externos e outros elementos. O resultado é salvo em um arquivo
CSV para fácil análise.

Funcionalidades principais:
* Rastreamento recursivo de páginas internas usando solicitações HTTP e
  BeautifulSoup para identificar links relativos e absolutos.
* Extração de elementos de SEO, como título da página, comprimento e
  presença de meta descrição (conforme boas práticas da Google que sugerem
  descrições únicas e descritivas para cada página【64134531397009†L439-L468】).
* Contagem de tags de cabeçalho (H1, H2, etc.) e verificação da presença de
  várias H1, algo que pode indicar problemas de estrutura.
* Identificação de imagens sem atributo `alt`, que podem impactar a
  acessibilidade e SEO.
* Classificação de links em internos e externos para entender a estrutura
  do site e potenciais questões de linkagem interna.
* Geração de um relatório tabular (CSV) contendo todos os dados coletados.

Uso:
    python seo_crawler.py <url_base> [--max-pages N] [--output arquivo.csv]

Exemplo:
    python seo_crawler.py https://exemplo.com --max-pages 100 --output relatorio_seo.csv

Dependências:
    - requests
    - beautifulsoup4
    - pandas

"""

from __future__ import annotations

import argparse
import csv
import re
import time
from collections import deque
from typing import Dict, List, Optional, Set, Tuple
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
import pandas as pd


def is_internal_link(link: str, base_domain: str) -> bool:
    """Verifica se um link pertence ao mesmo domínio base."""
    parsed = urlparse(link)
    # Se o link não especifica domínio (relativo), é interno
    if not parsed.netloc:
        return True
    return parsed.netloc == base_domain


def extract_seo_metrics(url: str, html: str) -> Dict[str, any]:
    """
    Extrai várias métricas de SEO de uma página HTML.

    Parâmetros:
        url: URL da página analisada.
        html: Conteúdo HTML da página.

    Retorna:
        Dicionário contendo métricas de SEO.
    """
    soup = BeautifulSoup(html, "html.parser")

    # Título da página
    title_tag = soup.find("title")
    title_text = title_tag.get_text().strip() if title_tag else ""
    title_length = len(title_text)

    # Meta descrição
    meta_desc_tag = soup.find("meta", attrs={"name": "description"})
    meta_desc = meta_desc_tag["content"].strip() if (meta_desc_tag and meta_desc_tag.get("content")) else ""
    meta_desc_length = len(meta_desc)

    # Meta robots
    meta_robots_tag = soup.find("meta", attrs={"name": "robots"})
    meta_robots = meta_robots_tag["content"].strip() if (meta_robots_tag and meta_robots_tag.get("content")) else ""

    # Canonical
    canonical_tag = soup.find("link", attrs={"rel": "canonical"})
    canonical = canonical_tag["href"].strip() if (canonical_tag and canonical_tag.get("href")) else ""

    # Cabeçalhos
    headings_count = {}
    for i in range(1, 7):
        headings = soup.find_all(f"h{i}")
        headings_count[f"h{i}_count"] = len(headings)
        # para h1, também coletamos o texto (pode haver mais de um, concatenamos)
        if i == 1:
            headings_count["h1_text"] = " | ".join(h.get_text().strip() for h in headings)

    # Imagens sem ALT
    images = soup.find_all("img")
    images_total = len(images)
    images_missing_alt = sum(1 for img in images if not img.get("alt"))

    # Links internos e externos
    anchor_tags = soup.find_all("a", href=True)
    internal_links = []
    external_links = []
    parsed_url = urlparse(url)
    base_domain = parsed_url.netloc
    for a in anchor_tags:
        href = a.get("href")
        if not href:
            continue
        full_url = urljoin(url, href)
        if is_internal_link(full_url, base_domain):
            internal_links.append(full_url)
        else:
            external_links.append(full_url)

    # Texto da página para contagem de palavras (remove scripts e estilos)
    for script in soup(["script", "style"]):
        script.decompose()
    text = soup.get_text(separator=" ", strip=True)
    words = re.findall(r"\w+", text)
    word_count = len(words)

    return {
        "url": url,
        "title": title_text,
        "title_length": title_length,
        "meta_description": meta_desc,
        "meta_description_length": meta_desc_length,
        "meta_robots": meta_robots,
        "canonical": canonical,
        **headings_count,
        "images_total": images_total,
        "images_missing_alt": images_missing_alt,
        "internal_links_count": len(internal_links),
        "external_links_count": len(external_links),
        "word_count": word_count,
    }


def crawl_website(base_url: str, max_pages: int = 100) -> List[Dict[str, any]]:
    """
    Rastreamento de um site a partir de uma URL base.

    Coleta as URLs internas e extrai métricas de SEO de cada página visitada. O
    rastreamento é limitado a `max_pages` para evitar loops infinitos em sites
    grandes.

    Parâmetros:
        base_url: URL de origem para começar o rastreamento.
        max_pages: Número máximo de páginas a analisar.

    Retorna:
        Lista de dicionários com métricas de cada página.
    """
    visited: Set[str] = set()
    queue: deque[str] = deque([base_url])
    results: List[Dict[str, any]] = []
    base_domain = urlparse(base_url).netloc

    session = requests.Session()
    session.headers.update({"User-Agent": "Mozilla/5.0 (compatible; SEO Auditor/1.0)"})

    while queue and len(visited) < max_pages:
        current_url = queue.popleft()
        # Normaliza URL removendo fragmentos
        current_url = current_url.split("#")[0]
        if current_url in visited:
            continue
        visited.add(current_url)
        try:
            start_time = time.time()
            response = session.get(current_url, timeout=10)
            load_time = time.time() - start_time
            status_code = response.status_code
        except requests.RequestException:
            # Falha ao recuperar a página
            results.append({"url": current_url, "error": "Falha na requisição"})
            continue

        content_type = response.headers.get("Content-Type", "")
        if "text/html" not in content_type:
            # Ignora arquivos não HTML (imagens, PDFs, etc.)
            continue

        metrics = extract_seo_metrics(current_url, response.text)
        metrics["status_code"] = status_code
        metrics["load_time_sec"] = round(load_time, 3)
        results.append(metrics)

        # Adiciona links internos à fila para rastrear, se ainda houver páginas
        if len(visited) < max_pages:
            soup = BeautifulSoup(response.text, "html.parser")
            for a in soup.find_all("a", href=True):
                href = a.get("href")
                if not href:
                    continue
                full_url = urljoin(current_url, href)
                parsed = urlparse(full_url)
                # Mantém apenas HTTP/S
                if parsed.scheme not in {"http", "https"}:
                    continue
                # Normaliza sem fragmento
                full_url = full_url.split("#")[0]
                if is_internal_link(full_url, base_domain) and full_url not in visited:
                    queue.append(full_url)

    return results


def save_to_csv(data: List[Dict[str, any]], output_path: str) -> None:
    """Salva a lista de métricas em um arquivo CSV usando pandas."""
    df = pd.DataFrame(data)
    df.to_csv(output_path, index=False, quoting=csv.QUOTE_ALL)


def main():
    parser = argparse.ArgumentParser(description="Rastreador SEO para sites")
    parser.add_argument("url", help="URL inicial para rastrear")
    parser.add_argument("--max-pages", type=int, default=100, help="Número máximo de páginas a rastrear (padrão: 100)")
    parser.add_argument("--output", type=str, default="seo_report.csv", help="Nome do arquivo CSV de saída")
    args = parser.parse_args()

    base_url = args.url
    max_pages = args.max_pages
    output_path = args.output

    print(f"Iniciando rastreamento em {base_url} (máx {max_pages} páginas)...")
    results = crawl_website(base_url, max_pages)
    print(f"Rastreamento concluído. Páginas analisadas: {len(results)}")
    print(f"Salvando relatório em {output_path}...")
    save_to_csv(results, output_path)
    print(f"Relatório salvo em {output_path}")


if __name__ == "__main__":
    main()