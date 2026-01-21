#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import argparse
import logging
import time
from collections import deque
from urllib.parse import urljoin, urlparse, urldefrag

import requests
from bs4 import BeautifulSoup


def setup_logger(level: str, log_file: str | None):
    logger = logging.getLogger("link_checker")
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.handlers.clear()

    fmt = logging.Formatter(
        fmt="%(asctime)s | %(levelname)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    logger.addHandler(sh)

    if log_file:
        fh = logging.FileHandler(log_file, encoding="utf-8")
        fh.setFormatter(fmt)
        logger.addHandler(fh)

    logger.propagate = False
    return logger


def normalize_url(base_url: str, href: str, logger: logging.Logger) -> str | None:
    if not href:
        return None
    href = href.strip()

    if href.startswith("#"):
        return None
    if href.startswith(("mailto:", "tel:", "javascript:", "data:")):
        return None

    abs_url = urljoin(base_url, href)
    abs_url, _frag = urldefrag(abs_url)

    p = urlparse(abs_url)
    if p.scheme not in ("http", "https"):
        logger.debug(f"Ignorando esquema nao http(s): {abs_url}")
        return None

    return abs_url


def same_domain(root: str, url: str) -> bool:
    return urlparse(root).netloc.lower() == urlparse(url).netloc.lower()


def is_html_response(resp: requests.Response) -> bool:
    ctype = (resp.headers.get("Content-Type") or "").lower()
    return "text/html" in ctype or "application/xhtml+xml" in ctype


def fetch(session: requests.Session, url: str, timeout: int, allow_redirects: bool, logger: logging.Logger):
    try:
        r = session.head(url, timeout=timeout, allow_redirects=allow_redirects)
        return r
    except requests.RequestException as e:
        logger.debug(f"HEAD falhou, tentando GET: {url} | {e}")

    r = session.get(url, timeout=timeout, allow_redirects=allow_redirects, stream=True)
    return r


def crawl(
    start_url: str,
    max_pages: int,
    delay: float,
    timeout: int,
    user_agent: str,
    include_external: bool,
    allow_redirects: bool,
    logger: logging.Logger,
):
    session = requests.Session()
    session.headers.update({"User-Agent": user_agent})

    start_url, _ = urldefrag(start_url)
    queue = deque([start_url])

    visited_pages = set()
    checked_urls = set()

    broken_404 = []
    broken_other = []
    errors = []

    logger.info(f"Iniciando crawl em: {start_url}")
    logger.info(
        f"Config: max_pages={max_pages}, delay={delay}, timeout={timeout}, "
        f"include_external={include_external}, allow_redirects={allow_redirects}"
    )

    while queue and len(visited_pages) < max_pages:
        page_url = queue.popleft()
        if page_url in visited_pages:
            continue
        visited_pages.add(page_url)

        logger.info(f"[PAGE {len(visited_pages)}/{max_pages}] GET {page_url}")

        try:
            resp = session.get(page_url, timeout=timeout, allow_redirects=allow_redirects)
            status = resp.status_code
            logger.debug(f"Status pagina: {status} | {page_url}")
        except requests.RequestException as e:
            msg = str(e)
            errors.append((page_url, msg))
            logger.warning(f"Falha ao baixar pagina: {page_url} | {msg}")
            continue

        if delay > 0:
            time.sleep(delay)

        if status >= 400:
            logger.debug(f"Pulando pagina com status >=400: {status} | {page_url}")
            continue

        if not is_html_response(resp):
            logger.debug(f"Pulando conteudo nao HTML: {page_url} | Content-Type={resp.headers.get('Content-Type')}")
            continue

        soup = BeautifulSoup(resp.text, "html.parser")
        tags = soup.find_all(["a", "link", "script", "img"])
        logger.debug(f"Encontradas {len(tags)} tags com href/src em {page_url}")

        for tag in tags:
            attr = "href" if tag.name in ("a", "link") else "src"
            href = tag.get(attr)

            link = normalize_url(page_url, href, logger)
            if not link:
                continue

            if not include_external and not same_domain(start_url, link):
                logger.debug(f"Ignorando externo: {link}")
                continue

            # checa cada URL uma vez
            if link not in checked_urls:
                checked_urls.add(link)

                logger.debug(f"Checando link: {link} (encontrado em {page_url})")
                try:
                    r = fetch(session, link, timeout=timeout, allow_redirects=allow_redirects, logger=logger)
                    code = r.status_code

                    if code == 404:
                        broken_404.append((link, page_url))
                        logger.warning(f"404: {link} | encontrado em: {page_url}")
                    elif code >= 400:
                        broken_other.append((code, link, page_url))
                        logger.info(f"{code}: {link} | encontrado em: {page_url}")
                    else:
                        logger.debug(f"OK {code}: {link}")

                except requests.RequestException as e:
                    msg = f"request_error: {e}"
                    errors.append((link, msg))
                    logger.warning(f"Erro ao checar: {link} | {msg}")

                if delay > 0:
                    time.sleep(delay)

            # adiciona para crawl se for pagina interna
            if same_domain(start_url, link) and link not in visited_pages:
                queue.append(link)

        logger.info(
            f"Progresso: pages={len(visited_pages)} | queue={len(queue)} | checked_urls={len(checked_urls)} | 404s={len(broken_404)}"
        )

    logger.info("Crawl finalizado.")
    logger.info(f"Resumo: pages={len(visited_pages)}, checked_urls={len(checked_urls)}, 404s={len(broken_404)}, errors={len(errors)}")
    return broken_404, broken_other, errors, visited_pages, checked_urls


def main():
    parser = argparse.ArgumentParser(description="Crawler simples para achar links quebrados (404) em um site.")
    parser.add_argument("url", help="URL inicial, ex: https://exemplo.com")
    parser.add_argument("--max-pages", type=int, default=500, help="Limite de paginas para crawl (default: 500)")
    parser.add_argument("--delay", type=float, default=0.2, help="Delay entre requisicoes em segundos (default: 0.2)")
    parser.add_argument("--timeout", type=int, default=15, help="Timeout das requisicoes em segundos (default: 15)")
    parser.add_argument("--user-agent", default="LinkCheckerBot/1.0 (+https://example.com/bot)", help="User-Agent")
    parser.add_argument("--include-external", action="store_true", help="Tambem checar links externos")
    parser.add_argument("--no-redirects", action="store_true", help="Nao seguir redirects (3xx)")
    parser.add_argument("--show-other-errors", action="store_true", help="Mostrar tambem outros erros 4xx/5xx")
    parser.add_argument("--log-level", default="INFO", help="DEBUG, INFO, WARNING, ERROR (default: INFO)")
    parser.add_argument("--log-file", default=None, help="Caminho do arquivo de log (opcional)")
    args = parser.parse_args()

    logger = setup_logger(args.log_level, args.log_file)

    broken_404, broken_other, errors, pages, urls = crawl(
        start_url=args.url,
        max_pages=args.max_pages,
        delay=args.delay,
        timeout=args.timeout,
        user_agent=args.user_agent,
        include_external=args.include_external,
        allow_redirects=not args.no_redirects,
        logger=logger,
    )

    print(f"Paginas visitadas: {len(pages)}")
    print(f"URLs checadas: {len(urls)}")
    print()

    print("=== 404 Encontrados ===")
    for link, found_on in broken_404:
        print(f"404: {link} | encontrado em: {found_on}")

    if args.show_other_errors and broken_other:
        print()
        print("=== Outros erros (>=400) ===")
        for code, link, found_on in broken_other:
            print(f"{code}: {link} | encontrado em: {found_on}")

    if errors:
        print()
        print("=== Erros de rede/timeout ===")
        for link, err in errors:
            print(f"ERR: {link} | {err}")


if __name__ == "__main__":
    main()
