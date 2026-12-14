#!/usr/bin/env python3
"""Build PLS's static website using Python 3's standard library only."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
from html import escape
import json
from pathlib import Path
import shutil
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent

SERVICE_LINKS = (
    ('/fta-tax-agent/', 'FTA Tax Agent', 'FTA Tax Agent in Dubai and UAE'),
    ('/services/accounting-bookkeeping-dubai/', 'Accounting and bookkeeping', 'Accounting and Bookkeeping Services in Dubai'),
    ('/services/corporate-tax-dubai/', 'Corporate Tax', 'Corporate Tax Advisory and Compliance in Dubai'),
    ('/services/vat-reviews-dubai/', 'VAT services', 'VAT Registration, Returns and Reviews in Dubai'),
    ('/services/zoho-books-e-invoicing-uae/', 'Zoho Books and e-invoicing', 'Zoho Books and UAE E-Invoicing Readiness'),
)

# Record substantial page changes; shared navigation updates do not refresh dates.
SERVICE_MODIFIED = {
    '/fta-tax-agent/': '2026-11-11',
    '/ar/fta-tax-agent/': '2026-11-30',
    '/services/accounting-bookkeeping-dubai/': '2026-11-05',
    '/services/corporate-tax-dubai/': '2026-12-09',
    '/services/vat-reviews-dubai/': '2026-12-10',
    '/services/zoho-books-e-invoicing-uae/': '2026-12-14',
}

HOME_PORTRAIT_SIZES = '(max-width: 380px) calc(100vw - 40px), (max-width: 800px) 340px, 360px'
PROFILE_PORTRAIT_SIZES = '(max-width: 550px) 260px, (max-width: 1000px) 280px, 300px'
TAX_AGENT_ALTERNATES = {'en': '/fta-tax-agent/', 'ar': '/ar/fta-tax-agent/', 'x-default': '/fta-tax-agent/'}
ARTICLE_CARD_SIZES = '(max-width: 800px) calc(100vw - 40px), 374px'
ARTICLE_FEATURED_SIZES = '(max-width: 800px) calc(100vw - 40px), 600px'
ARTICLE_COVER_SIZES = '(max-width: 800px) calc(100vw - 40px), (max-width: 1034px) calc(100vw - 64px), 970px'


def h(value):
    return escape(str(value), quote=True)


def parse_time(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Publication and build times must include a UTC offset.")
    return parsed


def icon(name="arrow"):
    paths = {
        "arrow": '<path d="M5 12h14m-6-6 6 6-6 6"/>',
        "external": '<path d="M14 4h6v6M20 4 10 14M20 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1h5"/>',
        "ledger": '<path d="M3 4h5a6 6 0 0 1 4 2 6 6 0 0 1 4-2h5v15h-5a6 6 0 0 0-4 2 6 6 0 0 0-4-2H3ZM12 6v15"/>',
        "document": '<path d="M14 3H5v18h14V8ZM14 3v5h5M8 12h8M8 16h6"/>',
        "chart": '<path d="M3 3v18h18M7 16v-5M12 16V7M17 16V4"/>',
        "compass": '<circle cx="12" cy="12" r="9"/><path d="m16 8-3 5-5 3 3-5Z"/>',
        "globe": '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c5 6 5 12 0 18-5-6-5-12 0-18"/>',
        "mail": '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 6 9 7 9-7"/>',
        "check": '<path d="m5 12 4 4L19 6"/>',
        "menu": '<path d="M4 6h16M4 12h16M4 18h16"/>',
    }
    return f'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{paths[name]}</svg>'


def link(url, label, css="text-link", glyph="arrow"):
    return f'<a class="{h(css)}" href="{h(url)}">{h(label)}{icon(glyph)}</a>'


def published_time(article):
    # Optional actual first-live timestamp takes precedence after publication is verified.
    return parse_time(article.get("actualPublicationAt") or article["publicationAt"])


def publication_label(article):
    date = published_time(article).astimezone(timezone.utc).astimezone(parse_time(article["publicationAt"]).tzinfo)
    return f"{date.day} {date.strftime('%B %Y')}"


class Builder:
    def __init__(self, at):
        self.at = at
        self.site = json.loads((ROOT / "content/site.json").read_text(encoding="utf-8"))
        self.manifest = json.loads((ROOT / "content/articles.json").read_text(encoding="utf-8"))
        variants_file = ROOT / 'content/image-variants.json'
        self.image_variants = self.validate_image_variants(json.loads(variants_file.read_text(encoding='utf-8')) if variants_file.is_file() else {})
        self.used_image_variants = set()
        self.base = self.site["baseUrl"].rstrip("/")
        # A new asset URL prevents returning visitors from mixing old styles/scripts with new HTML.
        self.asset_urls = {
            name: f"/assets/{Path(name).stem}.{hashlib.sha256((ROOT / 'assets' / name).read_bytes()).hexdigest()[:12]}{Path(name).suffix}"
            for name in ("site.css", "site.js")
        }
        if urlparse(self.base).scheme != "https" or not urlparse(self.base).netloc:
            raise ValueError("baseUrl must be an absolute HTTPS URL.")
        self.articles = []
        self.excluded = []
        for article in self.manifest["articles"]:
            if article["status"] in {"published", "scheduled"} and parse_time(article["publicationAt"]) <= at:
                if article.get("republishedAt") and parse_time(article["republishedAt"]) > at:
                    self.excluded.append(article["id"])
                    continue
                if article.get("actualPublicationAt") and published_time(article) > at:
                    self.excluded.append(article["id"])
                    continue
                self.articles.append(article)
            else:
                self.excluded.append(article["id"])
        self.articles.sort(key=published_time, reverse=True)

    def optimized_image_path(self, value):
        if not isinstance(value, str):
            raise ValueError('Optimized image paths must be strings.')
        path = Path(value)
        if path.is_absolute() or '..' in path.parts or path.parts[:2] != ('assets', 'optimized') or path.suffix.lower() != '.webp':
            raise ValueError('Optimized images must use local WebP paths under assets/optimized/.')
        source = (ROOT / path).resolve()
        if ROOT not in source.parents or (ROOT / 'assets/optimized').resolve() not in source.parents or not source.is_file():
            raise ValueError(f'Optimized image is missing or outside assets/optimized/: {value}')
        return path

    def validate_image_variants(self, manifest):
        if not isinstance(manifest, dict):
            raise ValueError('The image variants manifest must map original image paths to variant lists.')
        validated = {}
        for original, variants in manifest.items():
            if not isinstance(original, str):
                raise ValueError('Original image paths must be strings.')
            original_path = Path(original)
            source = (ROOT / original_path).resolve()
            if original_path.is_absolute() or '..' in original_path.parts or original_path.parts[:1] != ('assets',) or ROOT not in source.parents or (ROOT / 'assets').resolve() not in source.parents or not source.is_file():
                raise ValueError(f'Original image is missing or outside assets/: {original}')
            if not isinstance(variants, list) or not variants:
                raise ValueError(f'Image variants must be a non-empty list: {original}')
            previous_width = previous_height = 0
            seen_paths = set()
            validated[original] = []
            for variant in variants:
                if not isinstance(variant, dict):
                    raise ValueError(f'Image variant metadata must be an object: {original}')
                path = self.optimized_image_path(variant.get('path'))
                width, height, size = (variant.get(key) for key in ('width', 'height', 'bytes'))
                if any(not isinstance(value, int) or isinstance(value, bool) or value <= 0 for value in (width, height, size)):
                    raise ValueError(f'Image variant dimensions and bytes must be positive integers: {path}')
                if width <= previous_width or height <= previous_height or path in seen_paths:
                    raise ValueError(f'Image variants must have distinct paths and ascending dimensions: {original}')
                if (ROOT / path).stat().st_size != size:
                    raise ValueError(f'Image variant byte count does not match its file: {path}')
                previous_width, previous_height = width, height
                seen_paths.add(path)
                validated[original].append({'path': path.as_posix(), 'width': width, 'height': height, 'bytes': size})
        return validated

    def responsive_image(self, original, width, height, alt, *, sizes, css='', loading=None, decoding=None, fetchpriority=None):
        variants = self.image_variants.get(original, [])
        attributes = {'src': '/' + (variants[0]['path'] if variants else original)}
        if variants:
            attributes['srcset'] = ', '.join(f'/{variant["path"]} {variant["width"]}w' for variant in variants)
            attributes['sizes'] = sizes
            self.used_image_variants.update(variant['path'] for variant in variants)
        if css:
            attributes['class'] = css
        attributes.update({'width': width, 'height': height, 'alt': alt})
        for name, value in (('loading', loading), ('decoding', decoding), ('fetchpriority', fetchpriority)):
            if value is not None:
                attributes[name] = value
        return '<img ' + ' '.join(f'{name}="{h(value)}"' for name, value in attributes.items()) + '>'

    def company(self):
        return {
            "@type": "AccountingService", "@id": self.base + "/#company",
            "name": self.site["name"], "alternateName": self.site["legalName"],
            "url": self.base + "/", "logo": self.base + "/assets/pls-logo.png",
            "email": self.site["email"], "areaServed": {"@type": "Country", "name": "United Arab Emirates"},
            "description": self.site["homeDescription"],
            "telephone": self.site["telephone"],
            "sameAs": [profile["url"] for profile in self.site.get("companyProfiles", [])],
            "address": {"@type": "PostalAddress", "addressLocality": self.site["address"]["city"], "addressCountry": self.site["address"]["countryCode"]},
            "openingHoursSpecification": [{"@type": "OpeningHoursSpecification", "dayOfWeek": self.site["businessHours"]["days"], "opens": self.site["businessHours"]["opens"], "closes": self.site["businessHours"]["closes"]}],
            "hasOfferCatalog": {"@type": "OfferCatalog", "name": "Accounting and business services in the UAE", "itemListElement": [
                {"@type": "Offer", "itemOffered": {"@type": "Service", "name": item["title"], "description": item["text"]}}
                for item in self.site["services"]
            ]},
        }

    def person(self):
        return {
            "@type": "Person", "@id": self.base + "/ahmad-helwani/#person",
            "name": "Dr. Ahmad Helwani", "alternateName": "Ahmad Abdulmomen Helwani",
            "identifier": {"@type": "PropertyValue", "propertyID": "FTA TAAN", "value": "20004461"},
            "url": self.base + "/ahmad-helwani/",
            "image": self.base + "/assets/ahmad-helwani-profile-approved.png",
            "jobTitle": "Managing Partner", "worksFor": {"@id": self.base + "/#company"},
            "email": self.site["email"], "description": self.site["biography"],
            "knowsLanguage": ["English", "Arabic"],
            "knowsAbout": ["UAE VAT", "UAE Corporate Tax", "Accounting", "Zoho Books"],
            "affiliation": {"@type": "Organization", "name": "Bonnard Lawson Dubai", "url": "https://www.bonnard-lawson.com/"},
            "sameAs": [self.site["links"]["biography"], self.site["links"]["linkedin"]],
        }

    def header(self, active, lang='en'):
        if lang == 'ar':
            service_menu = ''.join(f'<a href="{h(path)}" hreflang="en">{h(label)}</a>' for path, label in (
                ('/ar/fta-tax-agent/', 'الوكيل الضريبي'),
                ('/services/accounting-bookkeeping-dubai/', 'المحاسبة ومسك الدفاتر'),
                ('/services/corporate-tax-dubai/', 'ضريبة الشركات'),
                ('/services/vat-reviews-dubai/', 'ضريبة القيمة المضافة'),
                ('/services/zoho-books-e-invoicing-uae/', 'زوهو والفوترة الإلكترونية')))
            service_menu = service_menu.replace('href="/ar/fta-tax-agent/" hreflang="en"', 'href="/ar/fta-tax-agent/" aria-current="page"')
            return f'''<a class="skip" href="#main">انتقل إلى المحتوى</a>
<header class="site-header"><div class="wrap nav-wrap">
<a class="brand" href="/" aria-label="الصفحة الرئيسية لـ PLS Accounting"><img src="/assets/pls-logo-compact.jpg" width="569" height="154" alt="PLS Accounting"></a>
<button class="nav-toggle" type="button" aria-controls="site-navigation" aria-expanded="false" aria-label="افتح قائمة التنقل">{icon('menu')}</button>
<nav class="nav" id="site-navigation" aria-label="التنقل الرئيسي"><details class="service-nav service-nav-current"><summary>الخدمات</summary><div class="service-nav-menu"><a href="/#services" hreflang="en">جميع الخدمات</a>{service_menu}</div></details><a href="/ahmad-helwani/" hreflang="en">د. أحمد حلواني</a><a href="/articles/" hreflang="en">المقالات</a><a href="/fta-tax-agent/" lang="en" hreflang="en">English</a><a class="nav-contact" href="#tax-enquiry">تواصل معنا</a></nav>
</div></header>'''
        profile_current = ' aria-current="page"' if active == "profile" else ""
        articles_current = ' aria-current="page"' if active == "articles" else ""
        service_menu = ''.join(f'<a href="{h(path)}">{h(label)}</a>' for path, label, _ in SERVICE_LINKS)
        services_class = ' service-nav-current' if active == 'services' else ''
        return f'''<a class="skip" href="#main">Skip to content</a>
<header class="site-header"><div class="wrap nav-wrap">
<a class="brand" href="/" aria-label="PLS Accounting home"><img src="/assets/pls-logo-compact.jpg" width="569" height="154" alt="PLS Accounting"></a>
<button class="nav-toggle" type="button" aria-controls="site-navigation" aria-expanded="false" aria-label="Open navigation">{icon('menu')}</button>
<nav class="nav" id="site-navigation" aria-label="Main navigation"><details class="service-nav{services_class}"><summary>Services</summary><div class="service-nav-menu"><a href="/#services">All services</a>{service_menu}</div></details><a href="/ahmad-helwani/"{profile_current}>Dr. Ahmad Helwani</a><a href="/articles/"{articles_current}>Articles</a><a class="nav-contact" href="/#contact">Contact</a></nav>
</div></header>'''

    def footer(self, lang='en'):
        if lang == 'ar':
            clients_link = '<a href="/clients/" hreflang="en">العملاء</a>' if self.site.get('clients') else ''
            profile_labels = {'LinkedIn': 'لينكدإن', 'Instagram': 'إنستغرام', 'Facebook': 'فيسبوك'}
            profiles = ''.join(f'<a href="{h(profile["url"])}">{h(profile_labels.get(profile["label"], profile["label"]))}</a>' for profile in self.site.get('companyProfiles', []))
            social = f'<nav class="footer-social" aria-label="حسابات PLS الرسمية"><span>تابع PLS</span>{profiles}</nav>' if profiles else ''
            return f'''<footer class="site-footer"><div class="wrap"><div class="footer-grid"><div class="footer-brand"><a href="/" aria-label="الصفحة الرئيسية لـ PLS Accounting"><img src="/assets/pls-logo.png" width="570" height="183" alt="PLS Accounting — Prime Ledger Solution for Accounting Services" loading="lazy"></a></div><nav class="footer-links" aria-label="روابط تذييل الصفحة"><a href="/#services" hreflang="en">الخدمات</a><a href="/ar/fta-tax-agent/">الوكيل الضريبي</a>{clients_link}<a href="/ahmad-helwani/" hreflang="en">د. أحمد حلواني</a><a href="/articles/" hreflang="en">المقالات</a><a href="{h(self.site['links']['taxes'])}">UAE Taxes</a><a href="mailto:{h(self.site['email'])}">راسل PLS</a></nav></div><div class="footer-contact"><p>دبي، الإمارات العربية المتحدة</p><p><a href="tel:{h(self.site['telephone'])}"><bdi lang="en">{h(self.site['phoneDisplay'])}</bdi></a></p><p>الاثنين–الجمعة، 8 صباحاً–5 مساءً (بتوقيت دبي)</p></div>{social}<div class="footer-base"><p>© {self.at.year} PLS Accounting. جميع الحقوق محفوظة.</p><p lang="en" dir="ltr">Prime Ledger Solution for Accounting Services</p></div></div></footer>'''
        clients_link = '<a href="/clients/">Clients</a>' if self.site.get('clients') else ''
        profiles = ''.join(f'<a href="{h(profile["url"])}">{h(profile["label"])}</a>' for profile in self.site.get('companyProfiles', []))
        social = f'<nav class="footer-social" aria-label="PLS company social profiles"><span>Follow PLS</span>{profiles}</nav>' if profiles else ''
        return f'''<footer class="site-footer"><div class="wrap"><div class="footer-grid"><div class="footer-brand"><a href="/" aria-label="PLS Accounting home"><img src="/assets/pls-logo.png" width="570" height="183" alt="PLS Accounting — Prime Ledger Solution for Accounting Services" loading="lazy"></a></div><nav class="footer-links" aria-label="Footer navigation"><a href="/#services">Services</a><a href="/fta-tax-agent/">FTA Tax Agent</a>{clients_link}<a href="/ahmad-helwani/">Dr. Ahmad Helwani</a><a href="/articles/">Articles</a><a href="{h(self.site['links']['taxes'])}">UAE Taxes</a><a href="mailto:{h(self.site['email'])}">Email PLS</a></nav></div><div class="footer-contact"><p>{h(self.site['address']['city'])}, UAE</p><p><a href="tel:{h(self.site['telephone'])}">{h(self.site['phoneDisplay'])}</a></p><p>{h(self.site['businessHours']['display'])}</p></div>{social}<div class="footer-base"><p>© {self.at.year} PLS Accounting. All rights reserved.</p><p>Prime Ledger Solution for Accounting Services</p></div></div></footer>'''

    def client_logo_path(self, client):
        logo = client.get('logo')
        if not logo:
            return None
        path = Path(logo)
        if path.is_absolute() or '..' in path.parts or path.parts[:2] != ('assets', 'clients') or path.suffix.lower() not in {'.png', '.jpg', '.jpeg', '.webp', '.svg'}:
            raise ValueError('Client logos must use local image paths under assets/clients/.')
        source = (ROOT / path).resolve()
        client_root = (ROOT / 'assets' / 'clients').resolve()
        if ROOT not in source.parents or client_root not in source.parents or not source.is_file():
            raise ValueError(f'Client logo is missing or outside assets/clients/: {logo}')
        return path

    def client_items(self, loading='eager'):
        clients = self.site.get('clients', [])
        if not clients:
            return ''
        items = []
        for index, client in enumerate(clients):
            name = client['name']
            logo = self.client_logo_path(client)
            if logo:
                width, height = int(client.get('logoWidth', 320)), int(client.get('logoHeight', 160))
                if width <= 0 or height <= 0:
                    raise ValueError('Client logo dimensions must be positive.')
                logo_class = 'client-logo client-logo-dark' if client.get('logoBackground') == 'dark' else 'client-logo'
                image_loading = 'eager' if loading == 'eager' and index < 6 else 'lazy'
                image = f'<span class="{logo_class}"><img src="/{h(logo.as_posix())}" alt="{h(name)} — PLS Accounting client" width="{width}" height="{height}" loading="{image_loading}" decoding="async"></span>'
            else:
                image = f'<span class="client-wordmark">{h(name)}</span>'
            items.append(f'<li class="client-item">{image}</li>')
        return ''.join(items)

    def clients_section(self):
        if not self.site.get('clients'):
            return ''
        return '''<section class="clients-section" id="clients" aria-labelledby="clients-title"><div class="wrap"><div class="clients-header"><h2 id="clients-title"><a href="/clients/">Our clients''' + icon('arrow') + '''</a></h2></div><p id="clients-instructions" class="clients-instructions">The logos move automatically. Click or tap the row, or press Space or Escape, to stop the motion. Swipe or use the left and right arrow keys to browse. Follow Our clients to view the full gallery.</p><div class="clients-viewport" tabindex="0" role="region" aria-label="Client logos" aria-describedby="clients-instructions"><div class="clients-track"><ul class="client-list">''' + self.client_items() + '</ul></div></div></div></section>'

    def clients_page(self):
        path = '/clients/'
        description = 'Explore businesses that work with PLS Accounting in Dubai and across the UAE, with our client logo gallery.'
        content = f'''<section class="page-hero"><div class="wrap">{self.breadcrumbs(path, 'Our clients')}<h1>Our clients</h1><p class="page-lead">A selection of businesses that work with PLS Accounting in Dubai and across the UAE.</p></div></section><section class="section clients-gallery" aria-label="PLS Accounting client gallery"><div class="wrap"><ul class="client-gallery-list">''' + self.client_items('lazy') + '</ul></div></section>'
        collection = {'@type': 'CollectionPage', '@id': self.base + path + '#page', 'url': self.base + path, 'name': 'Our clients | PLS Accounting', 'description': description, 'about': {'@id': self.base + '/#company'}}
        return self.page('Our Clients | PLS Accounting', description, path, content, [self.company(), collection])

    def breadcrumb_items(self, path, title):
        if path in {'/', '/404.html'}:
            return []
        if path == '/ar/fta-tax-agent/':
            return [('/', 'الرئيسية'), ('/#services', 'الخدمات'), (path, 'وكيل ضريبي في دبي والإمارات')]
        items = [('/', self.site['name'])]
        service_titles = {route: heading for route, _, heading in SERVICE_LINKS}
        if path in service_titles:
            items.append(('/#services', 'Services'))
            current = service_titles[path]
        elif path == '/ahmad-helwani/':
            current = 'Dr. Ahmad Helwani'
        elif path == '/clients/':
            current = 'Our clients'
        elif path == '/articles/':
            current = 'Articles'
        elif path.startswith('/articles/'):
            items.append(('/articles/', 'Articles'))
            current = next((article['title'] for article in self.articles if path == f'/articles/{article["slug"]}/'), title)
        else:
            return []
        return items + [(path, current)]

    def breadcrumbs(self, path, title):
        items = self.breadcrumb_items(path, title)
        parts = [f'<a href="{h(route)}">{h(label)}</a>' if index < len(items) - 1 else f'<span aria-current="page">{h(label)}</span>' for index, (route, label) in enumerate(items)]
        label = 'مسار الصفحة' if path.startswith('/ar/') else 'Breadcrumb'
        return f'<nav class="breadcrumbs" aria-label="{label}">' + '<span aria-hidden="true">/</span>'.join(parts) + '</nav>'

    def breadcrumb_graph(self, path, title):
        return {'@type': 'BreadcrumbList', '@id': self.base + path + '#breadcrumb', 'itemListElement': [
            {'@type': 'ListItem', 'position': index, 'name': label, 'item': self.base + route}
            for index, (route, label) in enumerate(self.breadcrumb_items(path, title), 1)
        ]}

    def page(self, title, description, path, content, graph=None, active="", image=None, image_alt="PLS Accounting logo", article=False, noindex=False, lang='en', alternates=None):
        url = self.base + path
        image = image or self.base + "/assets/pls-logo.png"
        canonical = "" if noindex else f'<link rel="canonical" href="{h(url)}">'
        alternate_links = ''.join(f'<link rel="alternate" hreflang="{h(language)}" href="{h(self.base + route)}">' for language, route in (alternates or {}).items())
        direction = ' dir="rtl"' if lang == 'ar' else ''
        robots = '<meta name="robots" content="noindex, follow">' if noindex else '<meta name="robots" content="max-image-preview:large">'
        verification = '<meta name="google-site-verification" content="zUTLfmqYzChhmWgAQjYGrYNKUWl5BHOes7OxhkO8JHI"><meta name="msvalidate.01" content="5369E22398CA740655C138DAD554D86F">' if path == "/" else ""
        graph = [dict(item) for item in (graph or [self.company()])]
        if not noindex and self.breadcrumb_items(path, title):
            breadcrumb = self.breadcrumb_graph(path, title)
            for item in graph:
                if item.get('@type') in {'WebPage', 'ProfilePage', 'CollectionPage'} and item.get('url') == url:
                    item['breadcrumb'] = {'@id': breadcrumb['@id']}
            graph.append(breadcrumb)
        structured = json.dumps({"@context": "https://schema.org", "@graph": graph}, ensure_ascii=False).replace("<", "\\u003c")
        return f'''<!doctype html>
<html lang="{h(lang)}"{direction}><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{h(title)}</title><meta name="description" content="{h(description)}"><meta name="theme-color" content="#303e9d">{canonical}{alternate_links}{robots}{verification}
<meta property="og:type" content="{'article' if article else 'website'}"><meta property="og:title" content="{h(title)}"><meta property="og:description" content="{h(description)}"><meta property="og:url" content="{h(url)}"><meta property="og:image" content="{h(image)}"><meta property="og:image:alt" content="{h(image_alt)}"><meta property="og:site_name" content="PLS Accounting"><meta name="twitter:card" content="{'summary_large_image' if article else 'summary'}">
<link rel="icon" href="/assets/pls-logo.png" type="image/png"><link rel="stylesheet" href="{h(self.asset_urls['site.css'])}"><script src="{h(self.asset_urls['site.js'])}" defer></script>
<script type="application/ld+json">{structured}</script></head><body>{self.header(active, lang)}<main id="main">{content}</main>{self.footer(lang)}</body></html>\n'''

    def faq(self):
        return '<div class="faq">' + "".join(f'<details><summary>{h(item["question"])}</summary><p>{h(item["answer"])}</p></details>' for item in self.site["faq"]) + '</div>'

    def article_card(self, article, featured=False):
        path = f'/articles/{article["slug"]}/'
        image = self.responsive_image(article['coverImage'], article['imageWidth'], article['imageHeight'], article['imageAlt'], sizes=ARTICLE_FEATURED_SIZES if featured else ARTICLE_CARD_SIZES, loading='lazy')
        return f'''<article class="article-card{' featured' if featured else ''}"><a class="article-image" href="{h(path)}" tabindex="-1" aria-hidden="true">{image}</a><div class="article-card-copy"><p class="article-meta"><time datetime="{published_time(article).date().isoformat()}">{h(publication_label(article))}</time><span>By Dr. Ahmad Helwani</span></p><h3><a href="{h(path)}">{h(article['title'])}</a></h3><p>{h(article['description'])}</p>{link(path,'Read article')}</div></article>'''

    def external_articles(self):
        cards = "".join(f'''<article class="external-card"><p class="eyebrow">UAE Taxes</p><h3><a href="{h(item['url'])}">{h(item['title'])}</a></h3><p>{h(item['description'])}</p><p class="byline">By Dr. Ahmad Helwani</p>{link(item['url'],'Read article',glyph='external')}</article>''' for item in self.site['externalArticles'])
        return f'''<section class="section related-section" aria-labelledby="more-articles-title"><div class="wrap"><div class="section-header"><div><p class="eyebrow">Further reading</p><h2 id="more-articles-title">More articles by Dr. Ahmad Helwani</h2></div><p>Practical explanations of UAE tax topics, published on UAE Taxes.</p></div><div class="external-grid">{cards}</div><div class="section-action">{link(self.site['links']['taxArticles'],'Read more articles','button secondary','external')}</div></div></section>'''

    def home(self):
        s, urls = self.site, self.site['links']
        def service_card(item):
            action = ''
            if item.get('url'):
                action_labels = {'/services/accounting-bookkeeping-dubai/': 'Accounting and bookkeeping', '/services/zoho-books-e-invoicing-uae/': 'Zoho Books & e-invoicing', '/services/vat-reviews-dubai/': 'VAT services', '/services/corporate-tax-dubai/': 'Corporate Tax services'}
                action = f'<a class="text-link service-action" href="{h(item["url"])}" aria-label="Explore {h(item["title"])}">{h(action_labels.get(item["url"], item["title"]))}{icon("arrow")}</a>'
            return f'''<article class="service-card"><div class="service-top"><span class="service-icon">{icon(item['icon'])}</span></div><h3>{h(item['title'])}</h3><p>{h(item['text'])}</p><ul class="service-tags">{''.join(f'<li>{h(tag)}</li>' for tag in item['tags'])}</ul>{action}</article>'''
        services = ''.join(service_card(item) for item in s['services'])
        cards = "".join(self.article_card(a,len(self.articles)==1) for a in self.articles[:4])
        if not cards:
            cards = '<p>Explore Dr. Ahmad Helwani’s existing articles on <a href="https://uae-taxes.com/tax-insights">UAE Taxes</a>.</p>'
        content = f'''<section class="hero" aria-labelledby="hero-title"><div class="wrap hero-grid"><div class="hero-copy"><p class="eyebrow">Prime Ledger Solution for Accounting Services</p><h1 id="hero-title">{h(s['heroTitle'])}</h1><p class="hero-intro">{h(s['heroIntro'])}</p><div class="button-row">{link('/#services','Explore our services','button')}{link('/ahmad-helwani/','Meet Dr. Ahmad','button secondary')}</div><p class="hero-note">{icon('globe')}UAE business support · English &amp; Arabic enquiries</p></div><div class="hero-art"><p class="art-label">A considered approach</p><div class="document"><div class="document-heading"><span class="document-symbol">{icon('ledger')}</span><p class="eyebrow">From records to decisions</p><h2>Bring the details together.</h2></div><div class="document-row"><div><strong>Understand your records</strong><small>Accounts, invoices &amp; supporting documents</small></div></div><div class="document-row"><div><strong>Clarify the question</strong><small>Business context &amp; information gaps</small></div></div><div class="document-row"><div><strong>Identify the next step</strong><small>A scope shaped around your needs</small></div></div><div class="document-footer">PLS Accounting <span>Records → context → decisions</span></div></div></div></div></section>
{self.clients_section()}
<div class="intro-band"><div class="wrap intro-grid"><div>{icon('ledger')}<span><strong>Accounting &amp; bookkeeping</strong><small>Organised records and useful information</small></span></div><div>{icon('document')}<span><strong>VAT &amp; Corporate Tax</strong><small>Registration, filing and advisory</small></span></div><div>{icon('globe')}<span><strong>English &amp; Arabic</strong><small>Enquiries in either language</small></span></div></div></div>
<section class="section" id="services" aria-labelledby="services-title"><div class="wrap"><div class="section-header"><div><p class="eyebrow">How we can help</p><h2 id="services-title">Accounting, Zoho Books and tax support</h2></div><p>Choose the service you need, then agree the scope, records and deliverables for your business.</p></div><div class="services-grid">{services}</div><p class="services-note">Start with our <a href="/services/accounting-bookkeeping-dubai/">accounting and bookkeeping services</a> or <a href="/services/zoho-books-e-invoicing-uae/">Zoho Books implementation</a>. For specialist tax advice, explore Dr. Ahmad Helwani’s <a href="{h(urls['taxes'])}">UAE Taxes website</a>.</p></div></section>
<section class="section profile-section" id="meet-dr-ahmad" aria-labelledby="profile-title"><div class="wrap profile-grid"><div class="profile-panel"><a class="profile-portrait-link" href="/ahmad-helwani/" aria-label="View Dr. Ahmad Helwani’s professional profile">{self.responsive_image('assets/ahmad-helwani-home-approved.png', 1122, 1402, 'Dr. Ahmad Helwani, Managing Partner of PLS Accounting', sizes=HOME_PORTRAIT_SIZES, css='profile-portrait adviser-portrait', loading='lazy', decoding='async')}</a><div class="profile-panel-caption"><p class="eyebrow">Managing Partner</p><h3>Dr. Ahmad Helwani</h3><p>UAE accounting, finance &amp; tax</p><span class="language">{icon('globe')} English &amp; Arabic</span></div></div><div class="profile-copy"><p class="eyebrow">Meet Dr. Ahmad Helwani</p><h2 id="profile-title">Experience with the details that matter.</h2><p>{h(s['biography'])}</p><p>His experience includes healthcare, real estate and industrial businesses. His Bonnard Lawson biography sets out his professional background and VAT and Corporate Tax tax-agent memberships.</p>{link('/ahmad-helwani/','Explore his professional profile')}<div class="profile-links">{link(urls['biography'],'Professional biography',glyph='external')}{link(urls['linkedin'],'LinkedIn profile',glyph='external')}</div></div></div></section>
<section class="section" id="approach" aria-labelledby="approach-title"><div class="wrap"><div class="section-header"><div><p class="eyebrow">Start with your business question</p><h2 id="approach-title">Context first. Then the detail.</h2></div><p>A useful first discussion starts with your business, the question you are facing and the records available.</p></div><div class="process-grid"><article class="process-step"><h3>Describe the question</h3><p>Share a short business overview, the relevant period and the issue you want to discuss.</p></article><article class="process-step"><h3>Identify the records</h3><p>Explain which accounts, invoices or supporting documents are available and what information is still missing.</p></article><article class="process-step"><h3>Discuss the scope</h3><p>Agree what needs to be reviewed and the next information to gather before an engagement begins.</p></article></div></div></section>
<section class="section tax-section" aria-labelledby="tax-title"><div class="wrap tax-grid"><div class="tax-copy"><p class="eyebrow">Specialist tax advice</p><h2 id="tax-title">Connect your accounts with the tax question.</h2><p>PLS coordinates accounting records and tax-return preparation. Dr. Ahmad Helwani’s UAE Taxes website explains his specialist VAT and Corporate Tax advisory services.</p><p>{link('/fta-tax-agent/','Explore FTA Tax Agent services')}</p><div class="button-row">{link(urls['vat'],'VAT advisory on UAE Taxes','button secondary')}{link(urls['corporateTax'],'Corporate Tax advisory on UAE Taxes','text-link')}</div></div><div class="deliverable"><p class="eyebrow">What you receive from a VAT review</p><h3>A written explanation and next steps.</h3><p>{h(s['vatDeliverable'])}</p><ul><li>{icon('check')}The issue and information reviewed</li><li>{icon('check')}Any unresolved information gaps</li><li>{icon('check')}Recommended next steps</li></ul></div></div></section>
<section class="section" id="articles" aria-labelledby="articles-title"><div class="wrap"><div class="section-header"><div><p class="eyebrow">PLS insights</p><h2 id="articles-title">Accounting and tax articles</h2></div><p>Practical guidance by Dr. Ahmad Helwani, with references to the sources behind each topic.</p></div><div class="articles-grid{' single-article' if len(self.articles)==1 else ''}">{cards}</div><div class="section-action">{link('/articles/','View all PLS articles','button secondary')}</div></div></section>
{self.external_articles()}
<section class="section faq-section" aria-labelledby="faq-title"><div class="wrap faq-grid"><div><p class="eyebrow">Before you get in touch</p><h2 id="faq-title">Accounting and tax questions</h2><p>A few useful details for your first enquiry.</p></div>{self.faq()}</div></section>
<section class="contact-section" id="contact" aria-labelledby="contact-title"><div class="wrap contact-grid"><div><p class="eyebrow">Contact PLS</p><h2 id="contact-title">Discuss your business question</h2><p>Share a short description of your business, the service or question involved, the relevant period and any approaching deadline.</p></div><div class="contact-box">{link('mailto:'+s['email'],s['email'],'email-link','mail')}<p class="contact-phone"><a href="tel:{h(s['telephone'])}">{h(s['phoneDisplay'])}</a></p><p>{h(s['address']['building'])}, {h(s['address']['city'])}, UAE<br>{h(s['businessHours']['display'])}</p><p>Enquiries are welcome in English or Arabic.</p></div></div></section>'''
        return self.page(s['homeTitle'],s['homeDescription'],'/',content,[self.company(),self.person()])

    def fta_tax_agent_page(self):
        path = '/fta-tax-agent/'
        title = 'FTA Tax Agent in Dubai & UAE | Dr. Ahmad Helwani'
        description = 'VAT and Corporate Tax support with Dr. Ahmad Helwani, FTA Tax Agent with Bonnard Lawson Dubai. Registration, returns, reviews and FTA matters.'
        s = self.site
        services = [
            ('ledger', 'VAT registration and compliance', 'From your registration position to the figures in your return.', [
                'VAT registration and deregistration reviews, applications and supporting records.',
                'Return preparation, VAT-ledger reconciliations and review of input-tax recovery.',
                'Invoice, contract and transaction reviews, including relevant import and export evidence.',
                'Refund-file preparation and review of the records supporting a VAT credit.']),
            ('chart', 'Corporate Tax advice and filing', 'Connect the accounting records with your tax position.', [
                'Corporate Tax registration and review of the entity and reporting period.',
                'Accounting-to-tax adjustments, calculations and draft annual returns.',
                'Focused advice on business activities, contracts, financing and related-party arrangements.',
                'Review of the records and information needed before a filing or decision.']),
            ('document', 'FTA queries, reviews and corrections', 'A structured response built on the facts and supporting evidence.', [
                'Review of FTA letters, information requests and the deadlines stated in them.',
                'Preparation of reconciliations and supporting files for a tax review or audit.',
                'Assessment of earlier returns and any required correction or voluntary disclosure.',
                'Reconsideration support: assess the grounds, evidence and appropriate next steps.']),
            ('compass', 'Specialist UAE tax advice', 'Agree a defined review for a particular transaction or structure.', [
                'Transfer pricing, related-party transactions and connected-person remuneration.',
                'Free-zone activities and Qualifying Free Zone Person eligibility questions.',
                'Family-foundation transparency and UAE tax-residency certificate enquiries.',
                'Real-estate transactions, tax groups and business-restructuring questions.']),
        ]
        service_cards = ''.join(f'''<article class="fta-service-card"><span class="service-icon">{icon(glyph)}</span><h3>{h(heading)}</h3><p>{h(intro)}</p><ul>{''.join(f'<li>{h(item)}</li>' for item in items)}</ul></article>''' for glyph, heading, intro, items in services)
        steps = [
            ('Explain the requirement', 'Share the business activity, tax period, issue and any approaching deadline.'),
            ('Agree the scope', 'Confirm the provider, entities, work, responsibilities, fees and written deliverables.'),
            ('Review the records', 'Resolve queries and discuss the proposed treatment, workings or draft response.'),
            ('Approve and retain', 'Approve any submission and retain the agreed workings and confirmation.'),
        ]
        process = ''.join(f'<article><h3>{h(heading)}</h3><p>{h(text)}</p></article>' for heading, text in steps)
        faqs = [
            ('Can you work with our existing accountant?', 'Yes. A focused tax review can start from accounts and schedules prepared by your team or another accountant. Any additional bookkeeping or reconciliation work is identified and scoped separately.'),
            ('Can we enquire before the documents are ready?', 'Yes. Start with your business activity, the relevant period, the question and any deadline. We can identify the records needed before you assemble the full file.'),
            ('Do you support businesses in Abu Dhabi?', 'Yes. Enquiries are welcome from Dubai, Abu Dhabi and across the UAE. Work can be coordinated remotely; any in-person meeting is arranged separately.'),
            ('What does an FTA Tax Agent engagement include?', 'The written scope identifies the tax, periods, entities, services and deliverables covered. Formal representation is arranged through Bonnard Lawson Dubai with the required appointment. The business retains its own tax obligations.'),
            ('How are fees agreed?', 'Fees depend on the issue, periods, entities, records and work required. The proposed scope and fees are agreed before work starts.'),
        ]
        faq_html = ''.join(f'<details><summary>{h(question)}</summary><p>{h(answer)}</p></details>' for question, answer in faqs)
        portrait = self.responsive_image('assets/ahmad-helwani-home-approved.png', 1122, 1402, 'Dr. Ahmad Helwani, FTA Tax Agent for VAT and Corporate Tax with Bonnard Lawson Dubai', sizes='(max-width: 550px) 240px, 320px', css='adviser-portrait', decoding='async', fetchpriority='high')
        content = f'''<section class="fta-hero" aria-labelledby="fta-title"><div class="wrap">{self.breadcrumbs(path, 'FTA Tax Agent')}<div class="fta-hero-grid"><div class="fta-hero-copy"><p class="eyebrow">VAT · Corporate Tax · UAE advisory</p><p class="language-switch"><a href="/ar/fta-tax-agent/" lang="ar" hreflang="ar" dir="rtl">العربية</a></p><h1 id="fta-title">FTA Tax Agent<br>in Dubai and UAE</h1><p class="fta-lead">Clear advice, organised records and practical next steps for your tax requirements.</p><p class="fta-role"><strong>Dr. Ahmad Helwani</strong> is an FTA Tax Agent for VAT and Corporate Tax with <strong>Bonnard Lawson Dubai</strong>.</p><div class="button-row">{link('tel:'+s['telephone'],'Call '+s['phoneDisplay'],'button')}{link('#tax-enquiry','Discuss your requirements','button secondary')}</div><ul class="fta-trust-list"><li>{icon('check')}TAAN 20004461</li><li>{icon('globe')}English &amp; Arabic</li><li>{icon('document')}Agreed written scope</li></ul></div><aside class="fta-adviser-card" aria-label="Your tax adviser"><div class="fta-portrait">{portrait}</div><div class="fta-adviser-caption"><h2>Dr. Ahmad Helwani</h2><p>FTA Tax Agent · VAT &amp; Corporate Tax<br>Bonnard Lawson Dubai</p><a class="text-link" href="/ahmad-helwani/">View professional profile{icon('arrow')}</a></div></aside></div></div></section>
<nav class="fta-section-nav" aria-label="On this page"><div class="wrap"><a href="#tax-services">Services</a><a href="#tax-deliverables">What you receive</a><a href="#tax-credentials">Your adviser</a><a href="#tax-questions">Questions</a><a href="#tax-enquiry">Contact</a></div></nav>
<section class="section" id="tax-services" aria-labelledby="fta-services-title"><div class="wrap"><div class="section-header"><div><p class="eyebrow">Support shaped around your business</p><h2 id="fta-services-title">From a single tax question<br>to ongoing compliance.</h2></div><p>Choose a defined review or discuss registration, return preparation and follow-up support. The work starts with the facts and records available.</p></div><div class="fta-service-grid">{service_cards}</div><div class="fta-scope-note"><p>Tax-agent work and any formal FTA representation are arranged through Bonnard Lawson Dubai under the agreed engagement and required appointment. Accounting, bookkeeping and systems support are provided separately through PLS Accounting.</p><p><strong>Preparing for a transfer pricing review?</strong> List the related parties, what each supplied, the amount charged and how the price was set. Dr. Ahmad Helwani’s <a href="/articles/transfer-pricing-practical-guide-uae-businesses/">UAE transfer pricing guide</a> shows how to document a shared service charge and reconcile it to the accounts.</p></div></div></section>
<section class="section fta-deliverables" id="tax-deliverables" aria-labelledby="fta-deliverables-title"><div class="wrap fta-detail-grid"><div><p class="eyebrow">Useful output</p><h2 id="fta-deliverables-title">Know what the work<br>will deliver.</h2><p>The engagement sets out what you receive. Depending on the scope, the completed file may include:</p><ul class="fta-checklist"><li>A written explanation of the issue and evidence reviewed.</li><li>Calculation and reconciliation workings.</li><li>A draft application, return or response for your review.</li><li>Outstanding records and recommended next steps.</li><li>Submission confirmation where filing is included.</li></ul></div><aside class="fta-records"><p class="eyebrow">Before the first discussion</p><h3>Start with the essentials.</h3><p>Business activity and entity details; relevant tax period; the decision or filing involved; and any deadline.</p><p>Useful records may include accounts, a trial balance, tax returns, invoices, contracts and FTA correspondence. Share a brief outline first so the relevant documents can be identified.</p><a class="text-link" href="#tax-enquiry">Discuss the records you have{icon('arrow')}</a></aside></div></section>
<section class="section" aria-labelledby="fta-process-title"><div class="wrap"><div class="section-header"><div><p class="eyebrow">A clear process</p><h2 id="fta-process-title">From enquiry to an agreed next step.</h2></div></div><div class="fta-process-grid">{process}</div></div></section>
<section class="section fta-credentials" id="tax-credentials" aria-labelledby="fta-credentials-title"><div class="wrap fta-detail-grid"><div><p class="eyebrow">Professional background</p><h2 id="fta-credentials-title">Experience behind<br>the advice.</h2><p>Dr. Ahmad Helwani has over fifteen years of UAE accounting, finance and tax experience, including healthcare, real estate and industrial businesses. He holds a DBA from SBS Swiss Business School and works in English and Arabic.</p><p>His tax-agent role is with Bonnard Lawson Dubai. As Managing Partner at PLS Accounting, he also supports accounting records, financial reporting and Zoho-based processes.</p><div class="profile-links">{link(s['links']['biography'],'Bonnard Lawson biography',glyph='external')}{link('/ahmad-helwani/','Full professional profile')}</div></div><aside class="fta-verification"><p class="eyebrow">Verify professional status</p><h3>FTA registered tax-agent directory</h3><dl><div><dt>Registered name</dt><dd>Ahmad Abdulmomen Helwani</dd></div><div><dt>TAAN</dt><dd>20004461</dd></div><div><dt>Listed firm</dt><dd>Bonnard Lawson (Dubai Branch)</dd></div></dl><p>Search “Helwani” in the official directory. Reference checked 5 November 2026.</p>{link(s['links']['ftaDirectory'],'Open the FTA directory','text-link','external')}<p class="fta-verification-note">Tax agents provide independent professional services; registration does not imply employment by or affiliation with the FTA.</p></aside></div></section>
<section class="section faq-section" id="tax-questions" aria-labelledby="fta-faq-title"><div class="wrap faq-grid"><div><p class="eyebrow">Before you get in touch</p><h2 id="fta-faq-title">Your questions,<br>answered.</h2><p>A few practical details about starting an engagement.</p></div><div class="faq fta-faq">{faq_html}</div></div></section>
<section class="section fta-resources" aria-labelledby="tax-guidance-title"><div class="wrap"><div class="section-header"><div><p class="eyebrow">Explore the issue</p><h2 id="tax-guidance-title">Tax guidance before your enquiry.</h2></div><p>PLS supports your accounting records and service enquiries. UAE Taxes brings together Dr. Ahmad Helwani’s detailed explanations of VAT and Corporate Tax questions.</p></div><div class="fta-resource-links">{link(s['links']['taxArticles'],'UAE Taxes articles and practical guides','button secondary','external')}{link(s['links']['vat'],'VAT guidance on UAE Taxes','text-link','external')}{link(s['links']['corporateTax'],'Corporate Tax guidance on UAE Taxes','text-link','external')}</div></div></section>
<section class="contact-section fta-contact" id="tax-enquiry" aria-labelledby="fta-contact-title"><div class="wrap contact-grid"><div><p class="eyebrow">Start a conversation</p><h2 id="fta-contact-title">What do you need<br>to resolve?</h2><p>Tell us about your business, the tax question, relevant period and deadline. We will identify the information needed to discuss the scope.</p>
<h3>Do you need a transfer pricing study for a related-party loan?</h3>
<p>If your company is borrowing from another group company, describe the currency, term, repayment schedule and any security or guarantee. Have the draft or signed loan agreement and any comparable bank offer ready. Dr. Ahmad Helwani can use these details to scope an interest rate benchmarking study.</p>
<p><a class="text-link" href="mailto:{h(s['email'])}?subject=Related-party%20loan%20benchmarking%20enquiry">Ask Dr. Ahmad Helwani about a loan benchmarking study</a></p>
<p class="fta-contact-scope">Enquiries from Dubai, Abu Dhabi and across the UAE.<br>English and Arabic · Remote consultations available.</p></div><div class="contact-box">{link('mailto:'+s['email']+'?subject=Tax%20agent%20enquiry',s['email'],'email-link','mail')}<p class="contact-phone"><a href="tel:{h(s['telephone'])}">{h(s['phoneDisplay'])}</a></p><p>{h(s['businessHours']['display'])}</p><p>Tax-agent services: Bonnard Lawson Dubai.<br>Accounting and bookkeeping: PLS Accounting.</p></div></div></section>'''
        person_id = self.base + '/ahmad-helwani/#person'
        service_id = self.base + path + '#service'
        service = {'@type': 'Service', '@id': service_id, 'name': 'FTA Tax Agent services — Dr. Ahmad Helwani', 'description': description, 'url': self.base + path, 'provider': {'@id': person_id}, 'serviceType': ['UAE VAT', 'UAE Corporate Tax', 'FTA tax-agent support'], 'areaServed': {'@type': 'Country', 'name': 'United Arab Emirates'}, 'availableLanguage': ['English', 'Arabic']}
        webpage = {'@type': 'WebPage', '@id': self.base + path + '#page', 'name': title, 'url': self.base + path, 'description': description, 'mainEntity': {'@id': service_id}, 'author': {'@id': person_id}, 'dateModified': SERVICE_MODIFIED[path], 'inLanguage': 'en'}
        faq = {'@type': 'FAQPage', '@id': self.base + path + '#questions', 'mainEntity': [{'@type': 'Question', 'name': question, 'acceptedAnswer': {'@type': 'Answer', 'text': answer}} for question, answer in faqs]}
        return self.page(title, description, path, content, [self.company(), self.person(), service, webpage, faq], active='services', image=self.base+'/assets/ahmad-helwani-home-approved.png', image_alt='Dr. Ahmad Helwani, FTA Tax Agent with Bonnard Lawson Dubai', alternates=TAX_AGENT_ALTERNATES)

    def fta_tax_agent_ar_page(self):
        path = '/ar/fta-tax-agent/'
        a = json.loads((ROOT / 'content/fta-tax-agent-ar.json').read_text(encoding='utf-8'))
        s = self.site
        cards = ''.join(f'''<article class="fta-service-card"><span class="service-icon">{icon(item['icon'])}</span><h3>{h(item['title'])}</h3><p>{h(item['intro'])}</p><ul>{''.join(f'<li>{h(text)}</li>' for text in item['items'])}</ul></article>''' for item in a['services'])
        process = ''.join(f'<article><h3>{h(item["title"])}</h3><p>{h(item["text"])}</p></article>' for item in a['steps'])
        faq_html = ''.join(f'<details><summary>{h(item["question"])}</summary><p>{h(item["answer"])}</p></details>' for item in a['faqs'])
        deliverables = ''.join(f'<li>{h(text)}</li>' for text in a['deliverables'])
        portrait = self.responsive_image('assets/ahmad-helwani-home-approved.png', 1122, 1402, 'د. أحمد حلواني، وكيل ضريبي لدى بونارد لوسون دبي لضريبة القيمة المضافة وضريبة الشركات', sizes='(max-width: 550px) 240px, 320px', css='adviser-portrait', decoding='async', fetchpriority='high')
        content = f'''<section class="fta-hero" aria-labelledby="fta-title"><div class="wrap">{self.breadcrumbs(path, a['title'])}<div class="fta-hero-grid"><div class="fta-hero-copy"><p class="eyebrow">ضريبة القيمة المضافة · ضريبة الشركات · العربية والإنجليزية</p><p class="language-switch"><a href="/fta-tax-agent/" lang="en" hreflang="en">English</a></p><h1 id="fta-title">وكيل ضريبي<br>في دبي والإمارات</h1><p class="fta-lead">{h(a['lead'])}</p><p class="fta-role">{h(a['introduction'])}</p><div class="button-row">{link('tel:'+s['telephone'],'اتصل بنا','button')}{link('#tax-enquiry','ناقش متطلبات شركتك','button secondary')}</div><ul class="fta-trust-list"><li>{icon('check')}<bdi lang="en">TAAN 20004461</bdi></li><li>{icon('globe')}العربية والإنجليزية</li><li>{icon('document')}نطاق عمل مكتوب</li></ul></div><aside class="fta-adviser-card" aria-label="مستشارك الضريبي"><div class="fta-portrait">{portrait}</div><div class="fta-adviser-caption"><h2>د. أحمد حلواني</h2><p>وكيل ضريبي · القيمة المضافة وضريبة الشركات<br>بونارد لوسون دبي</p>{link('/ahmad-helwani/','الملف المهني')}</div></aside></div></div></section>
<nav class="fta-section-nav" aria-label="محتويات الصفحة"><div class="wrap"><a href="#tax-services">الخدمات</a><a href="#tax-deliverables">المخرجات</a><a href="#tax-credentials">الخلفية المهنية</a><a href="#tax-questions">أسئلة شائعة</a><a href="#tax-enquiry">التواصل</a></div></nav>
<section class="section" id="tax-services" aria-labelledby="fta-services-title"><div class="wrap"><div class="section-header"><div><p class="eyebrow">دعم يناسب نشاطك</p><h2 id="fta-services-title">من سؤال ضريبي محدد<br>إلى دعم مستمر.</h2></div><p>نحدّد العمل المطلوب بعد فهم النشاط والفترة الضريبية والسجلات المتاحة، سواء كانت لديك مسألة محددة أو تحتاج إلى دعم في الإقرارات.</p></div><div class="fta-service-grid">{cards}</div><p class="fta-scope-note">تُرتّب خدمات الوكيل الضريبي وأي تمثيل رسمي أمام الهيئة من خلال بونارد لوسون دبي، وفق نطاق التكليف ومتطلبات التعيين. وتُقدّم خدمات المحاسبة ومسك الدفاتر ودعم الأنظمة بصورة منفصلة من خلال <bdi lang="en">PLS Accounting</bdi>.</p></div></section>
<section class="section fta-deliverables" id="tax-deliverables" aria-labelledby="fta-deliverables-title"><div class="wrap fta-detail-grid"><div><p class="eyebrow">مخرجات عملية</p><h2 id="fta-deliverables-title">اعرف ما ستحصل عليه.</h2><p>يحدّد التكليف المخرجات المتفق عليها. وبحسب نطاق العمل، قد يشمل الملف:</p><ul class="fta-checklist">{deliverables}</ul></div><aside class="fta-records"><p class="eyebrow">قبل المناقشة الأولى</p><h3>ابدأ بالمعلومات الأساسية.</h3><p>النشاط وبيانات المنشأة، والفترة المعنية، والسؤال أو الإقرار المطلوب، وأي موعد قريب.</p><p>قد تشمل المستندات الحسابات وميزان المراجعة والإقرارات والفواتير والعقود ومراسلات الهيئة. أرسل ملخصاً أولاً لتحديد السجلات المطلوبة.</p>{link('#tax-enquiry','ناقش المستندات المتاحة')}</aside></div></section>
<section class="section" aria-labelledby="fta-process-title"><div class="wrap"><div class="section-header"><div><p class="eyebrow">طريقة عمل واضحة</p><h2 id="fta-process-title">من الاستفسار إلى الخطوة التالية.</h2></div></div><div class="fta-process-grid">{process}</div></div></section>
<section class="section fta-credentials" id="tax-credentials" aria-labelledby="fta-credentials-title"><div class="wrap fta-detail-grid"><div><p class="eyebrow">الخلفية المهنية</p><h2 id="fta-credentials-title">خبرة تدعم المراجعة.</h2><p>تشمل خبرة د. أحمد حلواني أكثر من خمسة عشر عاماً في المحاسبة والتمويل والضرائب في الإمارات، والعمل مع قطاعات منها الرعاية الصحية والعقارات والصناعة. ويحمل دكتوراه في إدارة الأعمال من <bdi lang="en">SBS Swiss Business School</bdi>.</p><p>يعمل وكيلاً ضريبياً مع بونارد لوسون دبي. وبصفته الشريك الإداري لدى <bdi lang="en">PLS Accounting</bdi>، يدعم أيضاً السجلات المحاسبية والتقارير المالية وعمليات زوهو.</p><div class="profile-links">{link(s['links']['biography'],'السيرة المهنية لدى بونارد لوسون',glyph='external')}{link('/ahmad-helwani/','الملف المهني الكامل')}</div></div><aside class="fta-verification"><p class="eyebrow">التحقق من القيد</p><h3>دليل الوكلاء الضريبيين لدى الهيئة</h3><dl><div><dt>الاسم المسجّل</dt><dd><bdi lang="en">Ahmad Abdulmomen Helwani</bdi></dd></div><div><dt>رقم الوكيل الضريبي</dt><dd><bdi lang="en">TAAN 20004461</bdi></dd></div><div><dt>الجهة المدرجة</dt><dd><bdi lang="en">Bonnard Lawson (Dubai Branch)</bdi></dd></div></dl><p>ابحث عن <bdi lang="en">Helwani</bdi> في الدليل الرسمي وافتح النتيجة المطابقة. تاريخ التحقق المرجعي: 5 نوفمبر 2026.</p>{link(s['links']['ftaDirectory'],'افتح دليل الهيئة','text-link','external')}<p class="fta-verification-note">التسجيل المهني لا يعني أن الوكيل موظف لدى الهيئة أو تابع لها.</p></aside></div></section>
<section class="section faq-section" id="tax-questions" aria-labelledby="fta-faq-title"><div class="wrap faq-grid"><div><p class="eyebrow">قبل التواصل</p><h2 id="fta-faq-title">أسئلة شائعة.</h2><p>معلومات عملية لبدء مناقشة نطاق العمل.</p></div><div class="faq fta-faq">{faq_html}</div></div></section>
<section class="section fta-resources" aria-labelledby="tax-guidance-title"><div class="wrap"><div class="section-header"><div><p class="eyebrow">تعرّف إلى الموضوع</p><h2 id="tax-guidance-title">شروحات تساعدك على تحديد السؤال.</h2></div><p>تدعم PLS السجلات المحاسبية والاستفسارات عن الخدمات. ويضم موقع <bdi lang="en">UAE Taxes</bdi> شروحات د. أحمد حلواني المفصّلة لمسائل ضريبة القيمة المضافة وضريبة الشركات.</p></div><div class="fta-resource-links">{link(s['links']['taxArticles'],'مقالات وشروحات UAE Taxes','button secondary','external')}{link(s['links']['vat'],'موضوعات ضريبة القيمة المضافة','text-link','external')}{link(s['links']['corporateTax'],'موضوعات ضريبة الشركات','text-link','external')}{link('/articles/uae-corporate-tax-accounting-profit-and-taxable-income/#arabic','مثال عملي: من الربح المحاسبي إلى الدخل الخاضع لضريبة الشركات')}</div></div></section>
<section class="contact-section fta-contact" id="tax-enquiry" aria-labelledby="fta-contact-title"><div class="wrap contact-grid"><div><p class="eyebrow">لنبدأ بالمناقشة</p><h2 id="fta-contact-title">ما الذي تحتاج إلى بحثه؟</h2><p>أرسل وصفاً مختصراً للنشاط، والسؤال الضريبي، والفترة المعنية، وأي موعد قريب. سنتواصل لتحديد المعلومات اللازمة لمناقشة نطاق العمل.</p><h3>هل تحتاج إلى دراسة تسعير المعاملات في الإمارات؟</h3><p>اذكر الأطراف المعنية ونوع المعاملة والفترة المالية. مثلاً، إذا دفعت شركتك رسوم إدارة لشركة مرتبطة، فاذكر الخدمة وكيف حُدّدت الرسوم. يساعد ذلك د. أحمد حلواني على تحديد نطاق الدراسة وما إذا كانت هناك حاجة إلى مقارنة الأسعار.</p><p><a class="text-link" href="mailto:{h(s['email'])}?subject=%D8%A7%D8%B3%D8%AA%D9%81%D8%B3%D8%A7%D8%B1%20%D8%B9%D9%86%20%D8%AF%D8%B1%D8%A7%D8%B3%D8%A9%20%D8%AA%D8%B3%D8%B9%D9%8A%D8%B1%20%D8%A7%D9%84%D9%85%D8%B9%D8%A7%D9%85%D9%84%D8%A7%D8%AA">راسل د. أحمد حلواني بشأن دراسة تسعير المعاملات</a></p><p class="fta-contact-scope">نرحّب بالاستفسارات من دبي وأبوظبي ومختلف إمارات الدولة.<br>العربية والإنجليزية · إمكانية تنسيق العمل عن بُعد.</p></div><div class="contact-box"><a class="email-link" href="mailto:{h(s['email'])}"><bdi lang="en">{h(s['email'])}</bdi>{icon('mail')}</a><p class="contact-phone"><a href="tel:{h(s['telephone'])}"><bdi lang="en">{h(s['phoneDisplay'])}</bdi></a></p><p>الاثنين–الجمعة، 8 صباحاً–5 مساءً (بتوقيت دبي)</p><p>خدمات الوكيل الضريبي: بونارد لوسون دبي.<br>المحاسبة ومسك الدفاتر: <bdi lang="en">PLS Accounting</bdi>.</p></div></div></section>'''
        person = self.person()
        person.update({'name': 'د. أحمد حلواني', 'alternateName': ['Dr. Ahmad Helwani', 'Ahmad Abdulmomen Helwani'], 'jobTitle': 'الشريك الإداري', 'description': a['introduction']})
        person_id = person['@id']
        service_id = self.base + path + '#service'
        service = {'@type': 'Service', '@id': service_id, 'name': 'خدمات الوكيل الضريبي — د. أحمد حلواني', 'description': a['description'], 'url': self.base + path, 'provider': {'@id': person_id}, 'serviceType': ['ضريبة القيمة المضافة في الإمارات', 'ضريبة الشركات في الإمارات', 'خدمات الوكيل الضريبي'], 'areaServed': {'@type': 'Country', 'name': 'United Arab Emirates'}, 'availableLanguage': ['Arabic', 'English']}
        webpage = {'@type': 'WebPage', '@id': self.base + path + '#page', 'name': a['title'], 'url': self.base + path, 'description': a['description'], 'mainEntity': {'@id': service_id}, 'author': {'@id': person_id}, 'dateModified': SERVICE_MODIFIED[path], 'inLanguage': 'ar'}
        faq = {'@type': 'FAQPage', '@id': self.base + path + '#questions', 'inLanguage': 'ar', 'mainEntity': [{'@type': 'Question', 'name': item['question'], 'acceptedAnswer': {'@type': 'Answer', 'text': item['answer']}} for item in a['faqs']]}
        return self.page(a['title'], a['description'], path, content, [self.company(), person, service, webpage, faq], active='services', image=self.base+'/assets/ahmad-helwani-home-approved.png', image_alt='د. أحمد حلواني، وكيل ضريبي لدى بونارد لوسون دبي', lang='ar', alternates=TAX_AGENT_ALTERNATES)

    def service_page(self, path, title, description, lead, body, enquiry_hint, service_types):
        einvoicing = path == '/services/zoho-books-e-invoicing-uae/'
        mail_url = 'mailto:' + self.site['email'] + ('?subject=Accounting%20and%20UAE%20e-invoicing' if einvoicing else '')
        buttons = link(mail_url, 'Ask about e-invoicing' if einvoicing else 'Discuss your requirements', 'button', 'mail')
        if einvoicing:
            buttons += link('tel:' + self.site['telephone'], 'Call ' + self.site['phoneDisplay'], 'button secondary')
        buttons += link('/ahmad-helwani/', 'Meet Dr. Ahmad', 'button secondary')
        arabic_link = '<p><a lang="ar" dir="rtl" href="#arabic">خدماتنا بالعربية</a></p>' if einvoicing else ''
        related = ''.join(f'<li>{link(other_path, other_title)}</li>' for other_path, _, other_title in SERVICE_LINKS if other_path != path)
        content = f'''<section class="page-hero service-hero"><div class="wrap">{self.breadcrumbs(path, title)}<p class="eyebrow">Dubai and the UAE</p><h1>{h(title)}</h1><p class="page-lead">{h(lead)}</p><div class="button-row">{buttons}</div>{arabic_link}</div></section>
<section class="section service-detail-section"><div class="wrap service-layout"><div class="service-copy">{body}<section class="service-section service-professional"><h2>Your adviser</h2><p>Dr. Ahmad Helwani is Managing Partner at PLS Accounting and an FTA Tax Agent for VAT and Corporate Tax with Bonnard Lawson Dubai. Read his <a href="{h(self.site['links']['biography'])}">professional biography</a> for his background and check the <a href="https://tax.gov.ae/en/tax.support/tax.agents/registered.tax.agents.aspx">FTA registered tax-agent directory</a> to verify current registered tax-agent details.</p><p>Enquiries are welcome in English or Arabic. The work, responsibilities and written deliverables are agreed around your business and the records available.</p></section></div><aside class="service-enquiry" aria-labelledby="service-enquiry-title"><p class="eyebrow">Start an enquiry</p><h2 id="service-enquiry-title">Tell us what you need.</h2><p>{h(enquiry_hint)}</p>{link(mail_url,self.site['email'],'text-link','mail')}<p class="service-language">English and Arabic enquiries</p><nav class="service-related" aria-label="Other services"><h3>Explore other services</h3><ul>{related}</ul></nav></aside></div></section>'''
        service_id = self.base+path+'#service'
        service = {'@type':'Service','@id':service_id,'name':title,'serviceType':service_types,'description':description,'url':self.base+path,'provider':{'@id':self.base+'/#company'},'areaServed':{'@type':'Country','name':'United Arab Emirates'},'availableLanguage':['English','Arabic']}
        breadcrumb_id = self.base+path+'#breadcrumb'
        webpage = {'@type':'WebPage','@id':self.base+path+'#page','url':self.base+path,'name':title,'description':description,'mainEntity':{'@id':service_id},'author':{'@id':self.base+'/ahmad-helwani/#person'},'dateModified':SERVICE_MODIFIED[path],'inLanguage':'en','breadcrumb':{'@id':breadcrumb_id}}
        if einvoicing:
            webpage['inLanguage'] = ['en', 'ar']
        return self.page(title+' | PLS Accounting',description,path,content,[self.company(),self.person(),service,webpage],active='services')

    def accounting_service(self):
        body = '''<section class="service-section"><h2>Monthly accounting shaped around your business</h2><p>PLS supports businesses in Dubai and across the UAE with bookkeeping, bank reconciliations and financial reporting. Start with your current records and the decisions you need to make. We agree the scope, reporting period and responsibilities before work begins.</p><ul><li><strong>Bookkeeping.</strong> Organise sales, purchases, expenses and supporting documents in your agreed accounting system.</li><li><strong>Reconciliations.</strong> Compare bank and card statements with the ledger, review customer and supplier balances, and raise missing records or unexplained differences.</li><li><strong>Month-end review.</strong> Review the agreed closing entries and supporting schedules, including accruals, prepayments or fixed assets where relevant to the scope.</li><li><strong>Management reporting.</strong> Prepare the agreed reports and highlight balances or questions that need your attention.</li></ul></section>
<section class="service-section"><h2>Your reporting pack</h2><p>A recurring scope can include updated ledgers, reconciliation workings, a profit-and-loss report, balance sheet, receivables and payables summaries, and a list of outstanding queries. Cash-flow, inventory, project or branch reporting can be discussed where your records support it.</p><p>We agree whether reports are monthly, quarterly or for another period, who reviews them, and when you need to provide the records. Reporting dates depend on that agreed timetable and the information available.</p></section>
<section class="service-section"><h2>Getting started or changing accountant</h2><ol><li><strong>Review the starting position.</strong> Share your business activity, current software, latest accounts, monthly transaction volume and reporting needs.</li><li><strong>Agree the handover.</strong> Identify the records and exports available from your existing system or adviser, the periods already completed and any missing information.</li><li><strong>Review opening balances.</strong> Compare the starting trial balance with available bank statements and supporting schedules. Keep unresolved differences visible for management review.</li><li><strong>Set the recurring workflow.</strong> Agree who supplies invoices and statements, how questions are resolved, and who prepares, reviews and approves the reports.</li></ol></section>
<section class="service-section"><h2>Catch-up bookkeeping and older records</h2><p>If your books are behind, tell us which months are incomplete and which accounts or filings rely on them. We can agree a separate catch-up scope before, or alongside, a recurring service. Missing documents, unsupported balances and proposed corrections are identified for review; the work starts from the evidence available.</p><p>For a new system or migration, explore our <a href="/services/zoho-books-e-invoicing-uae/">Zoho Books implementation support</a>.</p></section>
<section class="service-section"><h2>How we agree the scope and fee</h2><p>A useful quotation starts with the work involved. Tell us about:</p><ul><li>Approximate monthly transactions, bank and card accounts, and currencies.</li><li>Your accounting software and the condition of existing records.</li><li>Stock, payroll, fixed assets, branches or project-reporting needs.</li><li>The reporting frequency, review support and any backlog periods.</li><li>Any VAT, Corporate Tax or year-end work to be included separately.</li></ul><p>The written scope identifies the deliverables, fee, responsibilities and any separately agreed work. Tax preparation can be coordinated with the accounts under the appropriate engagement and appointment arrangements.</p></section>
<section class="service-section"><h2>Records to start the discussion</h2><p>Share your trade licence, current accounting reports or trial balance, recent bank statements and approximate transaction volume. Explain how sales invoices, purchase bills, expense receipts and payroll summaries are kept. Include your relevant reporting period and any deadline. You can enquire before every document is ready.</p></section>
<section class="service-section"><h2>Accounting questions</h2><div class="faq service-faq"><details><summary>Can PLS take over from our current accountant?</summary><p>We can review a proposed handover using the records and exports available. The agreed scope should identify the starting date, opening balances, incomplete periods and responsibility for outstanding queries.</p></details><details><summary>Do we need to change accounting software?</summary><p>Tell us which system you use and what you need from it. We can discuss working with the available records or a separate setup or migration scope. PLS is a Zoho partner and provides Zoho Books implementation support.</p></details><details><summary>Are VAT and Corporate Tax returns included?</summary><p>Accounting and tax work are agreed explicitly in the written scope. Dr. Ahmad Helwani’s VAT and Corporate Tax tax-agent role is with Bonnard Lawson Dubai; the relevant provider and any appointment or filing responsibilities are confirmed for the engagement.</p></details><details><summary>Can we work with PLS remotely?</summary><p>PLS supports businesses in Dubai and across the UAE. We agree how documents, questions and reports are exchanged, with enquiries in English or Arabic.</p></details></div></section>'''
        return self.service_page('/services/accounting-bookkeeping-dubai/','Accounting and Bookkeeping Services in Dubai','Accounting and bookkeeping services in Dubai and the UAE: monthly records, reconciliations, management reporting and Zoho Books support from PLS Accounting.','Bookkeeping, bank reconciliations and useful management reports for businesses in Dubai and across the UAE. Agree a recurring accounting scope or discuss a handover, catch-up records and Zoho Books support.',body,'Tell us your business activity, current software, transaction volume, reporting frequency and any handover or backlog work. Call +971 58 595 1040 or email us to start.',['Bookkeeping','Account reconciliations','Financial reporting','Catch-up bookkeeping'])

    def corporate_tax_service(self):
        body = '''<section class="service-section"><h2>Corporate Tax support from records to return</h2><p>PLS helps businesses prepare for Corporate Tax registration and annual compliance by connecting their accounting records, business activities and supporting documents. An engagement can cover registration, a specific advisory question, annual tax calculations or Corporate Tax return filing support.</p><ul><li><strong>Registration and tax-period review.</strong> Review the entity details, business activities, financial year and existing FTA registration or correspondence.</li><li><strong>Accounts and tax calculations.</strong> Reconcile the trial balance and financial statements, identify relevant accounting-to-tax adjustments and prepare supporting calculations.</li><li><strong>Return preparation and filing support.</strong> Prepare the return information and relevant schedules, review outstanding questions and agree the submission responsibilities and authorisation.</li><li><strong>Transaction-specific advice.</strong> Review the facts behind a deduction, income item, related-party arrangement or proposed transaction. Free-zone, grouping or restructuring questions can be included in an agreed advisory scope.</li></ul></section>
<section class="service-section"><h2>How the engagement works</h2><ol><li><strong>Establish the position.</strong> Confirm the legal entity, tax period, registration status, records available and relevant filing or payment dates.</li><li><strong>Prepare and explain.</strong> Work through the accounts and transaction documents, record the proposed treatment and identify information needed to complete the calculations.</li><li><strong>Review and complete.</strong> Discuss the workings and return information with you, resolve the agreed review points and retain a clear record of the completed work.</li></ol></section>
<section class="service-section"><h2>What you receive</h2><p>The deliverables are set out in the engagement. For annual compliance work, these can include a Corporate Tax computation, supporting adjustment schedules, a return-preparation summary and a list of matters requiring your confirmation. An advisory review provides a written explanation of the question considered, the information reviewed and the recommended next steps.</p></section>
<section class="service-section"><h2>Records for your first discussion</h2><ul><li>Business activities, legal structure, trade licence and financial-year dates.</li><li>Corporate Tax registration details, previous returns and relevant FTA correspondence.</li><li>Available financial statements, trial balance and general ledger.</li><li>Contracts and records for the transactions you want reviewed.</li><li>Details of related parties, other group entities and any proposed changes.</li></ul></section>
<section class="service-section"><h2>Common questions</h2><div class="faq service-faq"><details><summary>Can you work with our existing accountant?</summary><p>Yes. We can agree how the accounting team will provide records, address reconciliation questions and review proposed adjustments. The respective preparation, approval and submission responsibilities are established at the start.</p></details><details><summary>Can I enquire before the accounts are complete?</summary><p>Yes. Share the records available and your financial-year dates. We can identify the information still needed and agree whether accounting preparation, a targeted review or annual filing support is the appropriate starting point.</p></details><details><summary>Can you review one transaction without preparing the whole return?</summary><p>Yes. Describe the transaction, the parties and the question to be resolved. We can agree a separate advisory review and explain how its conclusions should be reflected in the wider accounting or tax process.</p></details></div></section>
<section class="service-section service-resources"><h2>Further guidance</h2><p>Does your company pay its owner a salary or bonus? Our <a href="/articles/uae-owner-director-salary-bonus-corporate-tax/">guide to deducting owner-director pay</a> shows how to document the work and support the amount claimed.</p><p>Comparing your accounts with a draft return? See the <a href="/articles/uae-corporate-tax-accounting-profit-and-taxable-income/">worked example of accounting profit and UAE taxable income</a>, in English and Arabic.</p><p>Reviewing related-party transactions? Read our <a href="/articles/transfer-pricing-practical-guide-uae-businesses/">practical UAE transfer pricing guide</a> for a workflow covering transaction records, pricing methods and supporting documentation.</p><p>The FTA publishes the official <a href="https://tax.gov.ae/en/services/corporate.tax.registration.aspx">Corporate Tax registration requirements</a> and <a href="https://www.tax.gov.ae/Datafolder/Files/Guides/CT/CT-Returns-EN-11-11-2024.pdf">Corporate Tax Return Guide</a>. For specialist advice and practical explanations by Dr. Ahmad Helwani, explore <a href="https://uae-taxes.com/corporate-tax">Corporate Tax advisory on UAE Taxes</a>.</p></section>'''
        return self.service_page('/services/corporate-tax-dubai/','Corporate Tax Advisory and Compliance in Dubai','Corporate Tax registration, advisory, annual calculations and return filing support in Dubai and across the UAE, led by Dr. Ahmad Helwani.','PLS supports businesses in Dubai and across the UAE with Corporate Tax registration, accounting preparation, tax calculations and annual return filing support. Start with your business activities, financial year and the question or filing requirement you need to address.',body,'Include your business activities, financial-year dates, registration status and the Corporate Tax question or filing support you need.',['Corporate Tax registration support','Corporate Tax advisory','Corporate Tax calculations and return filing support'])

    def vat_review_service(self):
        body = '''<section class="service-section"><h2>Review the transaction behind the invoice</h2><p>A VAT question often depends on the contract, what was supplied, the parties involved and the supporting records. PLS combines invoice and transaction reviews with accounting and compliance support so the treatment can be understood and reflected in your records.</p><ul><li><strong>VAT invoice and credit-note reviews.</strong> Check the available document details, supporting records and treatment used in the accounts.</li><li><strong>Transaction analysis.</strong> Review domestic and cross-border transactions, imports, exports, reverse-charge questions and the evidence supporting the proposed VAT treatment.</li><li><strong>Input VAT and reconciliations.</strong> Review purchase records, supporting invoices and the relationship between the ledgers and VAT workings.</li><li><strong>Registration and return filing support.</strong> Review the business activities and registration position, prepare VAT return workings and agree the review and submission process.</li></ul></section>
<section class="service-section" id="cash-payment-vat"><h2>Can we recover VAT if we pay a supplier in cash?</h2>
<p>For supplies dated on or after 1 January 2027, check two limits before approving a cash purchase: AED 100,000 for each supply and AED 1 million across all supplies paid or intended to be paid in cash over any 12 consecutive months. Passing both checks still leaves the usual input VAT recovery conditions to review.</p>
<p><strong>Illustrative example.</strong> A Dubai wholesaler plans to pay AED 120,000 plus VAT in cash for one equipment purchase supplied on 12 January 2027. Two instalments of AED 60,000 would still relate to one supply above the limit. The decision prohibits splitting a supply, invoice or payment to avoid a threshold. Before payment, the buyer can arrange a verifiable bank transfer and keep the bank reference with the supplier invoice.</p>
<p>For a review, have the supply date, invoice, payment evidence and rolling cash-purchases total ready. <a href="mailto:ah@pls-uae.com?subject=VAT%20review%20of%20a%20cash%20purchase">Ask Dr. Ahmad Helwani to review a cash purchase</a>. <a href="https://mof.gov.ae/wp-content/uploads/2026/12/Ministerial-Decision-No.-256-of-2026-On-the-Financial-Threshold-and-Controls-Relating-to-Disallowance-of-Input-Tax-Recovery-Where-the-Consideration-is-Paid-or-Intended-to-be-Paid-in-Cash-en.pdf">Read Ministerial Decision No. 256 of 2026, Articles 3–5</a>.</p></section>
<section class="service-section"><h2>How a VAT review works</h2><ol><li><strong>Describe the issue.</strong> Identify the invoice or transaction, the relevant period, the parties and the VAT question.</li><li><strong>Bring the records together.</strong> Compare invoices and credit notes with contracts, orders, delivery or service records, payment information and the accounting entries.</li><li><strong>Explain the findings.</strong> Set out the information reviewed, the proposed treatment, any remaining questions and the accounting or compliance actions to consider.</li></ol><p>For ongoing VAT return work, we also agree how sales, purchases, imports and adjustments will be reconciled and reviewed for each relevant VAT period.</p></section>
<section class="service-section"><h2>What you receive</h2><p>A transaction review provides a written explanation of the issue considered, the supporting information reviewed, unresolved information gaps and recommended next steps. Where return preparation forms part of the engagement, the deliverables include the agreed VAT workings and a summary of items requiring your review or confirmation.</p></section>
<section class="service-section"><h2>Useful records to prepare</h2><ul><li>A short description of your business and the supply being reviewed.</li><li>VAT registration details, the relevant period and previous workings where applicable.</li><li>Invoices, credit notes and the related contracts or purchase orders.</li><li>Delivery, service, customs and payment records relevant to the transaction.</li><li>Supplier and customer details, including the countries involved.</li><li>Relevant FTA correspondence or earlier advice on the issue.</li></ul><p>If the FTA has written to you about a VAT return, note the tax period and reply date shown in the letter. For representation, see <a href="/fta-tax-agent/">Dr. Ahmad Helwani’s tax-agent role with Bonnard Lawson Dubai</a> (<a href="/ar/fta-tax-agent/" lang="ar" dir="rtl" hreflang="ar">بالعربية</a>).</p></section>
<section class="service-section"><h2>Common questions</h2><div class="faq service-faq"><details><summary>Can you review a single invoice?</summary><p>Yes. <a href="mailto:ah@pls-uae.com?subject=VAT%20invoice%20review">Ask Dr. Ahmad Helwani about a VAT invoice review</a>. Briefly describe what was supplied, the tax period and the question you want answered. We can then agree which records to review.</p></details><details><summary>Can you help with both registration and VAT returns?</summary><p>Yes. The scope can include a registration-position review, preparation of the required information and VAT return workings. We confirm the relevant periods, review responsibilities and submission arrangements for the engagement.</p></details><details><summary>Can our bookkeeping team use the findings?</summary><p>Yes. A written review can identify the records, tax coding or reconciliations that need attention. We can agree how to coordinate the resulting actions with your accountant or bookkeeping team.</p></details></div></section>
<section class="service-section service-resources"><h2>Further guidance</h2><p>If a customer has never paid an invoice, our <a href="/articles/uae-vat-bad-debt-relief-unpaid-invoice/">guide to VAT bad debt relief on unpaid invoices</a> explains when you can adjust the VAT and which records to keep.</p><p>The FTA's <a href="https://tax.gov.ae/en/taxes/Vat/vat.topics.aspx">VAT Topics</a> and <a href="https://tax.gov.ae/en/taxes/Vat/elearning.aspx">VAT learning resources</a> provide official guidance. For specialist VAT advice and Dr. Ahmad Helwani's approach to transaction reviews, explore <a href="https://uae-taxes.com/vat">VAT advisory on UAE Taxes</a>.</p></section>'''
        return self.service_page('/services/vat-reviews-dubai/','VAT Registration, Returns and Reviews in Dubai','VAT invoice and transaction reviews in Dubai, with written findings, evidence gaps and next steps. Registration and return support also available.','PLS supports Dubai and UAE businesses with VAT registration, VAT return preparation and filing support, and invoice and transaction reviews. We examine the transaction and its supporting records, explain the review findings and agree the next steps with your team.',body,'Describe the VAT question, relevant period and transaction. Explain which invoices, contracts and accounting records are available.',['VAT invoice and transaction reviews','VAT registration support','VAT return preparation and filing support'])

    def zoho_readiness_service(self):
        body = '''<section class="service-section"><h2>What would you like us to handle?</h2><p><strong>Getting started.</strong> We can review the records your team uses to issue and receive invoices, prepare Zoho Books and coordinate tests with your selected Accredited Service Provider (ASP). The ASP handles the electronic exchange and reporting.</p><p><strong>Monthly accounting.</strong> If you also need ongoing support, we can agree who checks rejected invoices, matches purchases to supplier bills and reconciles sales, credit notes and receipts each month. Ask us to include the checks you need in your scope of work.</p><p>For example, what happens if the provider lists 42 invoices but your sales register shows 41? See <a href="/articles/dubai-accounting-e-invoicing-month-end/">how an accountant investigates the difference</a>.</p></section>
<section class="service-section" id="arabic" lang="ar" dir="rtl"><h2>خدمات المحاسبة والفوترة الإلكترونية في دبي والإمارات</h2><p>يساعدك فريق المحاسبة في PLS على مراجعة بيانات العملاء والمورّدين وإعداد زوهو بوكس واختبار إرسال الفواتير واستلامها بالتنسيق مع مزوّد الخدمة المعتمد الذي تختاره. يتولّى المزوّد تبادل الفواتير والإبلاغ عن البيانات الضريبية المطلوبة.</p><p>هل طلب منك عميل رقم تسجيل في ضريبة القيمة المضافة وأنت مسجّل في ضريبة الشركات فقط؟ <a href="/articles/uae-e-invoicing-without-vat-registration/#arabic">اقرأ الرد المقترح وتحقّق من رقم البائع في الفاتورة الإلكترونية</a>.</p><p>يمكنك أيضاً الاتفاق معنا على مسك الدفاتر شهرياً ومطابقة المبيعات والمشتريات والإشعارات الدائنة والمدفوعات ومتابعة الفروق. اقرأ <a href="/articles/zoho-books-uae-e-invoicing-setup-checks/#arabic">كيف تتحقّق من تفعيل الربط في زوهو بوكس</a> أو <a href="/articles/dubai-accounting-e-invoicing-month-end/#arabic">كيف تطابق الفواتير مع حساباتك</a>.</p><p><a href="mailto:ah@pls-uae.com?subject=Accounting%20and%20UAE%20e-invoicing">راسلنا</a> باسم برنامج المحاسبة وعدد الفواتير الواردة والصادرة تقريباً في الشهر وما إذا كنت قد اخترت مزوّد الخدمة. لا حاجة لإرسال مستندات أو بيانات دخول.</p></section>
<section class="service-section"><h2>Zoho Books setup and migration</h2><p>As a Zoho partner, PLS helps businesses set up and use Zoho Books for invoicing, bookkeeping and financial reporting. The work starts with how your business operates: who prepares invoices, which records are available, how payments are reconciled and what your team needs to review.</p><ul><li><strong>Zoho Books setup.</strong> Configure the chart of accounts, opening balances, customer and supplier records, items and relevant accounting settings.</li><li><strong>Invoicing workflows.</strong> Review invoice information, credit notes, approval responsibilities, payment records and the connection to the ledger.</li><li><strong>Migration and reconciliation.</strong> Plan the transfer of agreed records from an existing system or spreadsheets, then review opening balances and imported information.</li><li><strong>Bookkeeping and team support.</strong> Agree the ongoing recordkeeping, reconciliations, reporting and user guidance your business needs.</li></ul></section>
<section class="service-section"><h2>Prepare for UAE e-invoicing</h2><p>The UAE framework uses structured invoice data exchanged electronically through Accredited Service Providers, with tax data reported to the FTA. A PDF or scanned invoice alone does not meet the Ministry of Finance's e-invoice definition. <a href="https://mof.gov.ae/en/about-us/initiatives/einvoicing/">MoF eInvoicing portal</a></p><p>PLS can review your transaction types and implementation phase, identify invoice-data gaps and coordinate the accounting workflow with your chosen provider. We confirm the relevant software edition, available functions and provider arrangements before agreeing the implementation steps.</p><p>Registered for Corporate Tax only? See <a href="/articles/uae-e-invoicing-without-vat-registration/">how to set up UAE e-invoicing without a VAT number</a>, including a reply you can send to a customer.</p><p>Already using Zoho Books? <a href="/articles/zoho-books-uae-e-invoicing-setup-checks/">Check the connection, the outgoing invoice and the incoming supplier bill</a>. If the supplier also emails you a copy, see <a href="/articles/uae-e-invoicing-duplicate-supplier-bills/">how to prevent duplicate purchases</a>.</p></section>
<section class="service-section"><h2>A practical implementation process</h2><ol><li><strong>Review the current setup.</strong> Understand your software, transaction volumes, invoicing process and records.</li><li><strong>Configure and prepare.</strong> Agree the settings, data cleanup, migration work and responsibilities needed for the chosen scope.</li><li><strong>Test the workflow.</strong> Trace outgoing and incoming invoices, credit notes, corrections and rejection handling through the provider connection and accounting entries.</li><li><strong>Hand over and support.</strong> Explain the agreed workflow to your team, record outstanding actions and establish the ongoing bookkeeping or review arrangements.</li></ol></section>
<section class="service-section"><h2>What you receive</h2><p>The agreed work can include a configuration record, migration and reconciliation workings, an invoice-data action list and an implementation plan with named responsibilities. We agree how testing results, remaining questions and user guidance will be documented before completion.</p></section>
<section class="service-section"><h2>Information for your first enquiry</h2><ul><li>Your business activities and approximate annual revenue.</li><li>The accounting software and edition you currently use.</li><li>Approximate invoice volumes and the main types of customer and supplier transactions.</li><li>Who approves invoices and credit notes. Please keep documents and login details private.</li><li>Any selected ASP, planned implementation date and migration requirements.</li></ul></section>
<section class="service-section"><h2>Common questions</h2><div class="faq service-faq"><details><summary>How does PLS work with our service provider?</summary><p>PLS supports accounting setup, data preparation and workflow review. Your selected Accredited Service Provider performs the required electronic exchange and reporting functions. We coordinate the responsibilities and testing relevant to the agreed project.</p></details><details><summary>Do we need to replace our accounting software?</summary><p>We first review your current system, available features and provider connection. That review informs whether configuration, a different edition or migration should form part of the project.</p></details><details><summary>Can you provide bookkeeping after setup?</summary><p>Yes. Ongoing bookkeeping, reconciliations and reporting can be included in a separate or continuing agreed scope, with clear responsibility for the records and reviews needed each period.</p></details></div></section>
<section class="service-section service-resources"><h2>Further guidance</h2><p>Visit the <a href="https://mof.gov.ae/en/about-us/initiatives/einvoicing/">Ministry of Finance eInvoicing portal</a> for official system and provider information. Zoho publishes its current UAE product information on the <a href="https://www.zoho.com/ae/books/">Zoho Books website</a>.</p></section>'''
        return self.service_page('/services/zoho-books-e-invoicing-uae/','Accounting and E-Invoicing Services in Dubai','PLS helps Dubai and UAE businesses prepare for e-invoicing, set up Zoho Books, test with their chosen ASP and reconcile monthly accounts.','Need help setting up e-invoicing and keeping your books up to date? PLS Accounting supports businesses in Dubai and across the UAE with Zoho Books setup, invoice checks and ongoing bookkeeping.',body,'Tell us your software, how many invoices you send and receive each month and whether you have chosen a provider. Say if you need setup, monthly accounting or both.',['Zoho Books setup and migration','Monthly accounting and bookkeeping','UAE e-invoicing readiness support'])

    def profile(self):
        s, urls = self.site, self.site['links']
        accounting = next(service for service in s['services'] if service.get('url') == '/services/accounting-bookkeeping-dubai/')
        content = f'''<section class="page-hero profile-page-hero"><div class="wrap">{self.breadcrumbs('/ahmad-helwani/', 'Dr. Ahmad Helwani')}<div class="profile-hero-grid"><div class="profile-hero-copy"><p class="eyebrow">Managing Partner, PLS Accounting · Tax Agent, Bonnard Lawson Dubai</p><h1>Dr. Ahmad Helwani</h1><p class="page-lead">{h(s['biography'])}</p><div class="button-row">{link('mailto:'+s['email'],'Discuss your requirements','button','mail')}{link(urls['taxes'],'Explore UAE Taxes','button secondary','external')}</div></div><figure class="profile-hero-portrait">{self.responsive_image('assets/ahmad-helwani-profile-approved.png', 1122, 1402, 'Dr. Ahmad Helwani, Managing Partner of PLS Accounting, in a modern office', sizes=PROFILE_PORTRAIT_SIZES, css='adviser-portrait', decoding='async', fetchpriority='high')}</figure></div></div></section>
<section class="section"><div class="wrap profile-detail"><div class="profile-main"><section class="detail-block"><h2>Professional roles and background</h2><p>At PLS Accounting, Ahmad supports businesses with accounting, bookkeeping, financial reporting and Zoho-based processes. PLS is a Zoho partner, providing Zoho Books setup and UAE e-invoicing readiness support.</p><p>His VAT and Corporate Tax tax-agent role is with Bonnard Lawson Dubai. The engagement identifies the relevant service provider, responsibilities and any required FTA appointment arrangements.</p><p>His <a href="{h(urls['biography'])}">Bonnard Lawson professional biography</a> describes his education, professional memberships and experience across healthcare, real estate and industrial businesses.</p><p>The FTA’s public <a href="{h(urls['ftaDirectory'])}">Registered Tax Agents directory</a> lists Ahmad Abdulmomen Helwani, TAAN 20004461, with Bonnard Lawson (Dubai Branch), Dubai. Search for “Helwani” in the directory. Checked 5 November 2026.</p></section><section class="detail-block"><h2>Tax and accounting support</h2><div class="profile-services"><article><h3>Accounting and bookkeeping</h3><p>{h(accounting['text'])}</p>{link('/services/accounting-bookkeeping-dubai/','Explore accounting and bookkeeping')}</article><article><h3>Corporate Tax advisory and filing</h3><p>Registration, review of accounting-to-tax adjustments, annual computations, return preparation and filing support.</p>{link('/services/corporate-tax-dubai/','Explore Corporate Tax services')}</article><article><h3>VAT returns and transaction reviews</h3><p>Registration and return support, with invoice and transaction reviews explaining the records, proposed treatment and next steps.</p>{link('/services/vat-reviews-dubai/','Explore VAT services')}</article><article><h3>Zoho Books and e-invoicing</h3><p>Accounting setup, migration, invoicing workflows, reconciliations and preparation for coordination with an Accredited Service Provider.</p>{link('/services/zoho-books-e-invoicing-uae/','Explore Zoho and e-invoicing support')}</article></div></section><section class="detail-block"><h2>Education and working languages</h2><ul><li>Doctor of Business Administration, SBS Swiss Business School (2023).</li><li>Master of Applied Business Research, SBS Swiss Business School.</li><li>Master of Business Administration, major in Banking and Finance, Geneva Business School.</li><li>English and Arabic.</li></ul></section><section class="detail-block"><h2>Scope a UAE transfer pricing study</h2><p>If your company pays a related business a management fee, describe the services you received, the period they cover and how you calculated the fee. Dr. Ahmad Helwani’s <a href="/articles/transfer-pricing-practical-guide-uae-businesses/">transfer pricing guide</a> explains how to connect the agreement to your accounts. You can use the first discussion to identify which transactions need a study and whether a benchmark would help.</p>{link('mailto:'+s['email']+'?subject=UAE%20transfer%20pricing%20study','Email Dr. Ahmad Helwani about a transfer pricing study','text-link','mail')}</section><section class="detail-block"><h2>Prepare for a discussion</h2><p>Describe your business activity, the service you need, the relevant period and any approaching deadline. Explain which accounts, invoices, contracts or other supporting records are available. You can enquire before every document has been gathered.</p>{link('mailto:'+s['email'],s['email'],'button','mail')}</section></div><aside class="profile-sidebar" aria-labelledby="references-title"><p class="eyebrow">Professional references</p><h2 id="references-title">Work and background</h2><p>Explore the professional biography, registered-agent verification route and practical guidance.</p><ul><li>{link(urls['biography'],'Bonnard Lawson biography',glyph='external')}</li><li>{link(urls['ftaDirectory'],'FTA tax-agent directory',glyph='external')}</li><li>{link(urls['linkedin'],'LinkedIn profile',glyph='external')}</li><li>{link(urls['taxes'],'UAE Taxes',glyph='external')}</li><li>{link('/articles/','PLS articles')}</li></ul><p class="sidebar-note">English &amp; Arabic enquiries<br><a href="mailto:{h(s['email'])}">{h(s['email'])}</a></p></aside></div></section>'''
        profile = {"@type":"ProfilePage","@id":self.base+'/ahmad-helwani/#profile',"url":self.base+'/ahmad-helwani/',"name":"Dr. Ahmad Helwani | PLS Accounting","mainEntity":{"@id":self.base+'/ahmad-helwani/#person'},"primaryImageOfPage":self.base+'/assets/ahmad-helwani-profile-approved.png'}
        return self.page('Dr. Ahmad Helwani | UAE Tax Agent & PLS Accounting','Dr. Ahmad Helwani, FTA Tax Agent for VAT and Corporate Tax with Bonnard Lawson Dubai and Managing Partner of PLS Accounting. English and Arabic enquiries.','/ahmad-helwani/',content,[self.company(),self.person(),profile],active='profile',image=self.base+'/assets/ahmad-helwani-profile-approved.png',image_alt='Dr. Ahmad Helwani, Managing Partner of PLS Accounting')

    def article_index(self):
        cards = ''.join(self.article_card(a,len(self.articles)==1) for a in self.articles)
        if not cards:
            cards='<p>Explore the existing articles on UAE Taxes below.</p>'
        content=f'''<section class="page-hero"><div class="wrap">{self.breadcrumbs('/articles/', 'Articles')}<p class="eyebrow">PLS insights</p><h1>Accounting and tax articles</h1><p class="page-lead">Practical UAE guidance by Dr. Ahmad Helwani, with clear authorship and references to primary sources.</p></div></section><section class="section"><div class="wrap"><div class="articles-grid{' single-article' if len(self.articles)==1 else ''}">{cards}</div></div></section>{self.external_articles()}'''
        collection={"@type":"CollectionPage","@id":self.base+'/articles/#page',"url":self.base+'/articles/',"name":"Accounting and tax articles","mainEntity":{"@type":"ItemList","itemListElement":[{"@type":"ListItem","position":i,"url":self.base+'/articles/'+a['slug']+'/','name':a['title']} for i,a in enumerate(self.articles,1)]}}
        return self.page('Accounting & Tax Articles | PLS Accounting','Read practical UAE accounting and tax articles by Dr. Ahmad Helwani, including e-invoicing readiness and referenced guidance for businesses.','/articles/',content,[self.company(),self.person(),collection],active='articles')

    def article_service_link(self, article):
        services = {
            'uae-e-invoicing-what-businesses-need-to-do-before-2027': ('/services/zoho-books-e-invoicing-uae/', 'Explore Zoho Books and e-invoicing support'),
            'uae-e-invoicing-are-you-ready': ('/services/zoho-books-e-invoicing-uae/', 'Explore Zoho Books and e-invoicing support'),
            'tax-planning-vs-tax-evasion-in-the-uae-where-is-the-line': ('/services/corporate-tax-dubai/', 'Explore Corporate Tax advisory and filing'),
            'ai-and-tax-services-what-the-future-means-for-uae-businesses': ('/services/accounting-bookkeeping-dubai/', 'Explore accounting and bookkeeping support'),
        }
        service = services.get(article['slug'])
        if not service and article.get('servicePath'):
            path = article['servicePath']
            labels = {
                '/services/accounting-bookkeeping-dubai/': 'Explore accounting and reporting support',
                '/services/corporate-tax-dubai/': 'Explore Corporate Tax advisory and filing',
                '/services/zoho-books-e-invoicing-uae/': 'Explore Zoho Books and e-invoicing support',
            }
            service = (path, labels.get(path, 'Explore the related PLS service'))
        if not service:
            return ''
        return '<p class="eyebrow">Related PLS service</p><p>' + link(*service) + '</p>'

    def article_page(self, article):
        path=f'/articles/{article["slug"]}/'
        body=(ROOT/article['bodyFragment']).read_text(encoding='utf-8')
        actual=published_time(article)
        image=self.base+'/'+article['coverImage']
        cover = self.responsive_image(article['coverImage'], article['imageWidth'], article['imageHeight'], article['imageAlt'], sizes=ARTICLE_COVER_SIZES, fetchpriority='high')
        updated = ''
        publication_prefix = 'Originally published on LinkedIn' if article.get('originalSource') else 'Published'
        publication_datetime = article.get('originalPublicationAt', actual.isoformat())
        if article.get('dateModified') and parse_time(article['dateModified']) > actual:
            modified = parse_time(article['dateModified'])
            modified_label = f"{modified.day} {modified.strftime('%B %Y')}"
            updated = f'<small class="article-updated">Updated <time datetime="{h(modified.isoformat())}">{h(modified_label)}</time></small>'
        content=f'''<article class="article-page"><header class="article-header"><div class="reading-wrap">{self.breadcrumbs(path, article['title'])}<p class="eyebrow">UAE accounting &amp; tax insights</p><h1>{h(article['title'])}</h1><p class="article-deck">{h(article['description'])}</p><div class="article-byline"><span>By <a href="/ahmad-helwani/">Dr. Ahmad Helwani</a><small>Managing Partner, PLS Accounting</small></span><span>{publication_prefix} <time datetime="{h(publication_datetime)}">{h(publication_label(article))}</time>{updated}</span></div></div></header><figure class="article-cover reading-wide">{cover}<figcaption>{h(article['imageCaption'])}</figcaption></figure><div class="article-body reading-wrap">{body}</div><footer class="article-end reading-wrap">{self.article_service_link(article)}<p class="eyebrow">About the author</p><h2>Dr. Ahmad Helwani</h2><p>{h(self.site['biography'])}</p>{link('/ahmad-helwani/','View professional profile')}<div class="article-return">{link('/articles/','More PLS articles')}{link(self.site['links']['taxArticles'],'Read more articles on UAE Taxes',glyph='external')}</div></footer></article>'''
        posting={"@type":"BlogPosting","@id":self.base+path+'#article',"headline":article['title'],"description":article['description'],"url":self.base+path,"mainEntityOfPage":{"@type":"WebPage","@id":self.base+path},"datePublished":publication_datetime,"dateModified":article.get('dateModified',actual.isoformat()),"author":{"@id":self.base+'/ahmad-helwani/#person'},"publisher":{"@id":self.base+'/#company'},"image":{"@type":"ImageObject","url":image,"width":article['imageWidth'],"height":article['imageHeight']},"inLanguage":article.get("inLanguage","en"),"isAccessibleForFree":True,"citation":article['sourceLinks']}
        if article.get('originalSource'):
            posting['isBasedOn'] = article['originalSource']
        page_title = article.get('seoTitle') or article['title'] + ' | PLS Accounting'
        if not article.get('seoTitle') and len(page_title) > 70:
            page_title = article['title']
        return self.page(page_title,article['description'],path,content,[self.company(),self.person(),posting],active='articles',image=image,image_alt=article['imageAlt'],article=True)

    def not_found(self):
        content=f'''<section class="section not-found"><div class="wrap"><p class="eyebrow">Page not found</p><h1>Let’s get you back on track.</h1><p>The page you’re looking for may have moved. Explore PLS’s services or browse our latest articles.</p><div class="button-row">{link('/','Return home','button')}{link('/articles/','Browse articles','button secondary')}</div></div></section>'''
        return self.page('Page Not Found | PLS Accounting','Return to PLS Accounting’s services, professional profile and UAE tax articles.','/404.html',content,noindex=True)

    def build(self, output):
        output=output.resolve()
        # The builder never deletes or replaces a source directory, even if a bad output is supplied.
        if output == ROOT or output in ROOT.parents or (ROOT in output.parents and output != ROOT/'public') or output.name != 'public':
            raise ValueError('Output must be a directory named public, separate from all source directories.')
        if output.exists():
            shutil.rmtree(output)
        output.mkdir(parents=True)
        self.used_image_variants.clear()
        (output/'assets').mkdir()
        for filename in ['pls-logo.png','pls-logo-compact.jpg','ahmad-helwani-home-approved.png','ahmad-helwani-profile-approved.png','site.css','site.js']:
            shutil.copy2(ROOT/'assets'/filename,output/'assets'/filename)
        for filename, asset_url in self.asset_urls.items():
            shutil.copy2(ROOT/'assets'/filename, output/asset_url.lstrip('/'))
        for client in self.site.get('clients', []):
            logo = self.client_logo_path(client)
            if logo:
                target = output / logo
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / logo, target)
        pages={'index.html':self.home(),'ahmad-helwani/index.html':self.profile(),'articles/index.html':self.article_index(),'404.html':self.not_found(),
               'fta-tax-agent/index.html':self.fta_tax_agent_page(),
               'ar/fta-tax-agent/index.html':self.fta_tax_agent_ar_page(),
               'services/accounting-bookkeeping-dubai/index.html':self.accounting_service(),
               'services/corporate-tax-dubai/index.html':self.corporate_tax_service(),
               'services/vat-reviews-dubai/index.html':self.vat_review_service(),
               'services/zoho-books-e-invoicing-uae/index.html':self.zoho_readiness_service()}
        if self.site.get('clients'):
            pages['clients/index.html'] = self.clients_page()
        for article in self.articles:
            for filename,hash_key in [('bodyFragment','bodyFragmentSha256'),('coverImage','coverImageSha256')]:
                source=(ROOT/article[filename]).resolve()
                if ROOT not in source.parents:
                    raise ValueError('Article source paths must remain within the repository.')
                if hashlib.sha256(source.read_bytes()).hexdigest()!=article[hash_key]:
                    raise ValueError(f'Approved content hash mismatch: {article["id"]} {filename}')
            target=output/article['coverImage']
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(ROOT/article['coverImage'],target)
            pages[f'articles/{article["slug"]}/index.html']=self.article_page(article)
        # Rendering records responsive variants only for eligible, published pages.
        for image in sorted(self.used_image_variants):
            path = self.optimized_image_path(image)
            target = output / path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / path, target)
        for filename,html in pages.items():
            destination=output/filename
            destination.parent.mkdir(parents=True,exist_ok=True)
            destination.write_text(html,encoding='utf-8')
        locations=[('/',None),('/ahmad-helwani/',None),('/articles/',None)]+[(path,SERVICE_MODIFIED[path]) for path,_,_ in SERVICE_LINKS]+[(f'/articles/{a["slug"]}/',parse_time(a.get('dateModified',published_time(a).isoformat())).date().isoformat()) for a in self.articles]
        locations.append(('/ar/fta-tax-agent/', SERVICE_MODIFIED['/ar/fta-tax-agent/']))
        if self.site.get('clients'):
            locations.append(('/clients/', '2026-10-30'))
        page_images = {
            '/': ['assets/ahmad-helwani-home-approved.png'],
            '/ahmad-helwani/': ['assets/ahmad-helwani-profile-approved.png'],
            '/fta-tax-agent/': ['assets/ahmad-helwani-home-approved.png'],
            '/ar/fta-tax-agent/': ['assets/ahmad-helwani-home-approved.png'],
            **{f'/articles/{article["slug"]}/': [article['coverImage']] for article in self.articles},
        }
        if self.site.get('clients'):
            page_images['/clients/'] = list(dict.fromkeys(logo.as_posix() for client in self.site['clients'] if (logo := self.client_logo_path(client))))
        sitemap_entries = []
        for path, date in locations:
            images = ''.join(f'<image:image><image:loc>{h(self.base + "/" + image)}</image:loc></image:image>' for image in page_images.get(path, []))
            modified = f'<lastmod>{h(date)}</lastmod>' if date else ''
            sitemap_entries.append(f'<url><loc>{h(self.base + path)}</loc>{modified}{images}</url>\n')
        sitemap = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">\n' + ''.join(sitemap_entries) + '</urlset>\n'
        (output/'sitemap.xml').write_text(sitemap,encoding='utf-8')
        (output/'robots.txt').write_text(f'User-agent: *\nAllow: /\n\nUser-agent: OAI-SearchBot\nAllow: /\n\nSitemap: {self.base}/sitemap.xml\n',encoding='utf-8')
        (output/'_headers').write_text('/*\n  X-Content-Type-Options: nosniff\n  Referrer-Policy: strict-origin-when-cross-origin\n  X-Frame-Options: SAMEORIGIN\n\n/assets/*\n  Cache-Control: public, max-age=86400\n',encoding='utf-8')
        report={'buildAt':self.at.isoformat(),'canonicalBase':self.base,'includedArticles':[a['id'] for a in self.articles],'excludedArticles':self.excluded,'output':str(output),'htmlPages':len(pages)}
        (ROOT/'build-report.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
        print(f'Built {len(pages)} pages and {len(self.articles)} eligible article(s) in {output.name}/.')
        return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--at',help='Timezone-aware ISO timestamp for isolated release-boundary checks. Omit in production.')
    parser.add_argument('--output',type=Path,default=ROOT/'public',help='Destination directory (must be named public).')
    args=parser.parse_args()
    at=parse_time(args.at) if args.at else datetime.now(timezone.utc)
    Builder(at).build(args.output)


if __name__=='__main__':
    main()
