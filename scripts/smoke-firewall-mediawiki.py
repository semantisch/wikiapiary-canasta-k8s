#!/usr/bin/env python3
"""Read-only regression cases for observed MediaWiki WAF collisions."""
import argparse
import json
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET


def cases():
    params = json.dumps({"subject": "!_(Video_Game)_Wiki", "ns": 0, "iw": "",
                         "subobject": "", "options": {"dir": None, "lang": "en",
                         "group": None, "offset": None}, "type": "html"})
    benign = [
        ('Cyrillic revision batch', '/w/api.php', {'action': 'query', 'prop': 'revisions', 'rvprop': 'ids', 'titles': 'Энциклопедия журнала За рулем|Энциклопедия журнала За рулем/General|Энциклопедия журнала За рулем/Extensions', 'format': 'json'}, 'POST'),
        ('Newsbin revision batch', '/w/api.php', {'action': 'query', 'prop': 'revisions', 'rvprop': 'ids', 'titles': 'Newsbin|Newsbin/General|Newsbin/Extensions|Newsbin/Statistics snapshot', 'format': 'json'}, 'GET'),
        ('Newsbin edit title without token', '/w/api.php', {'action': 'edit', 'title': 'Newsbin/Extensions', 'format': 'json'}, 'POST'),
        ('Newsbin purge title', '/w/api.php', {'action': 'purge', 'titles': 'Newsbin/Extensions', 'format': 'json'}, 'POST'),
        ('BASE64 Whois title', '/w/index.php', {'title': 'BASE64_Tecnologia_-_Wiki/Whois', 'oldid': '6841596', 'diff': 'next'}, 'GET'),
        ('IRB edit title without token', '/w/api.php', {'action': 'edit', 'title': 'IRB WikiDesk/General', 'format': 'json'}, 'POST'),
        ('PHP-like purge title', '/w/api.php', {'action': 'purge', 'titles': 'Wiki Power System (powersystem.info)', 'format': 'json'}, 'POST'),
        ('IRB batch titles', '/w/api.php', {'action': 'query', 'prop': 'revisions', 'rvprop': 'ids', 'titles': 'IRB WikiDesk|IRB WikiDesk/General', 'format': 'json'}, 'GET'),
        ('Diff batch titles', '/w/api.php', {'action': 'query', 'prop': 'revisions', 'rvprop': 'ids', 'titles': 'Buddhism Chat (wiki.buddhism-chat.org)|Diff.wiki (diff.wiki)', 'format': 'json'}, 'GET'),
        ('San batch titles', '/w/api.php', {'action': 'query', 'prop': 'revisions', 'rvprop': 'ids', 'titles': 'San Francisco Rush Wiki (sfrush.org)|San Francisco Rush Wiki (sfrush.org)/General', 'format': 'json'}, 'GET'),
        ('MMC batch titles', '/w/api.php', {'action': 'query', 'prop': 'revisions', 'rvprop': 'ids', 'titles': 'MMC Manuals (mmc-manuals.ru)|MMC Manuals (mmc-manuals.ru)/General', 'format': 'json'}, 'GET'),
        ('Metadata local URL', '/w/api.php', {'action': 'edit', 'title': 'User:WikiBees Manager/WAF validation', 'text': '{{General siteinfo|server=http://127.0.0.1}}', 'format': 'json'}, 'POST'),
        ('Metadata HTML example', '/w/api.php', {'action': 'edit', 'title': 'User:WikiBees Manager/WAF validation', 'text': '{{Extension in use|Extension author=<meta http-equiv="refresh" content="0">}}', 'format': 'json'}, 'POST'),
        ("Literal database revision title", "/w/api.php", {"action": "query", "prop": "revisions", "rvprop": "ids", "titles": "Intranet Movie Database (intranet-movies.wikibase.cloud)", "format": "json"}, "GET"),
        ("Literal database edit title without token", "/w/api.php", {"action": "edit", "title": "Intranet Movie Database (intranet-movies.wikibase.cloud)", "format": "json"}, "POST"),
        ("Reviewed Rick and Morty revision title", "/w/api.php", {"action": "query", "prop": "revisions", "rvprop": "ids", "titles": "Rick and Morty Time (rickandmortytime.com)", "format": "json"}, "GET"),
        ("Reviewed Rick and Morty edit title without token", "/w/api.php", {"action": "edit", "title": "Rick and Morty Time (rickandmortytime.com)", "format": "json"}, "POST"),
        ("Literal STD revision title", "/w/api.php", {"action": "query", "prop": "revisions", "rvprop": "ids", "titles": "STD (terminologickyportal.sk)", "format": "json"}, "GET"),
        ("SMW literal PHP-like title", "/w/api.php", {"action": "smwbrowse", "browse": "subject", "params": json.dumps({"subject": "Simon's Help System (wiki.bunnfamily.nz)", "ns": 0}), "format": "json"}, "GET"),
        ("Whois semantic browse", "/w/index.php", {"title": "Special:Browse", "article": "Sveti_Vlas/Whois", "offset": "0", "group": "hide"}, "GET"),
        ("Literal PHP-like revision title", "/w/api.php", {"action": "query", "prop": "revisions", "rvprop": "ids", "titles": "System (wiki.bunnfamily.nz)", "format": "json"}, "GET"),
        ("Literal PHP-like edit title without token", "/w/api.php", {"action": "edit", "title": "System (wiki.bunnfamily.nz)", "format": "json"}, "POST"),
        ("Bulk revision titles", "/w/api.php", {"action": "query", "prop": "revisions", "rvprop": "ids", "titles": "Main Page|Script Gallerie Photos de Carlito (albumphoto.charles-gaudon.com)", "format": "json"}, "GET"),
        ("ResourceLoader history module", "/w/load.php", {"modules": "mediawiki.action.history", "only": "scripts", "lang": "en"}, "GET"),
        ("Whois article", "/w/index.php", {"title": "Sveti_Vlas/Whois"}, "GET"),
        ("Whois backlinks", "/w/index.php", {"title": "Special:WhatLinksHere", "target": "Sveti_Vlas/Whois", "limit": "1"}, "GET"),
        ("Whois feed", "/w/api.php", {"action": "feedrecentchanges", "target": "Sveti_Vlas/Whois", "feedformat": "atom", "limit": "1"}, "GET"),
        ("Whois login return", "/w/index.php", {"title": "Special:UserLogin", "returnto": "Sveti_Vlas/Whois"}, "GET"),
        ("SMW subject JSON", "/w/api.php", {"action": "smwbrowse", "browse": "subject", "params": params, "format": "json"}, "POST"),
        ("SMW literal Database title", "/w/api.php", {"action": "smwbrowse", "browse": "subject", "params": json.dumps({"subject": "ViewSonic User Guide Database (manuals.viewsonic.com)", "ns": 0}), "format": "json"}, "GET"),
        ("SMW literal UTF-8 title", "/w/api.php", {"action": "smwbrowse", "browse": "subject", "params": json.dumps({"subject": "База знаний VINTEO (wiki.vinteo.com)", "ns": 0}, ensure_ascii=False), "format": "json"}, "GET"),
        ("Login history query", "/w/index.php", {"title": "Special:UserLogin", "returnto": "Main_Page", "returntoquery": "action=history&offset=20171030191406%7C3939931&limit=50"}, "GET"),
        ("Account browse query", "/w/index.php", {"title": "Special:CreateAccount", "returnto": "Special:Browse", "returntoquery": "offset=0&dir=both&article=ZDXPedia%2FNamespaces&group=hide"}, "GET"),
        ("Login exclamation title", "/w/index.php", {"title": "Special:UserLogin", "returnto": "Special:Browse/:Snap!-20Wiki-23Extension-5FGuidedTour"}, "GET"),
        ("Login ampersand title", "/w/index.php", {"title": "Special:UserLogin", "returnto": "Blackheat Freeroam & RP Wiki/Skins"}, "GET"),
        ("Article with .com suffix", "/wiki/Wiki.GIS.com", {}, "GET"),
        ("Dollar sign article title", "/wiki/" + urllib.parse.quote("A.I.M.$_(エイムズ)_Wiki", safe=""), {}, "GET"),
    ]
    for name, path, query, method in benign:
        yield name, path, query, method, False
    for name, path, query, method in benign:
        yield "XSS still denied: " + name, path, {**query, "waf_probe": "<script>alert(1)</script>"}, method, True
    yield "ResourceLoader traversal denied", "/w/load.php", {"modules": "../../etc/passwd"}, "GET", True
    yield "Cyrillic title XSS still denied", "/w/api.php", {"action": "query", "prop": "revisions", "titles": "Энциклопедия журнала За рулем|<script>alert(1)</script>"}, "POST", True
    yield "Cyrillic exception excludes other fields", "/w/api.php", {"action": "query", "prop": "revisions", "titles": "Энциклопедия журнала За рулем", "waf_probe": "<script>alert(1)</script>"}, "POST", True
    yield "Revision title SQL injection denied", "/w/api.php", {"action": "query", "prop": "revisions", "titles": "1 UNION SELECT password FROM users--"}, "GET", True
    yield "Edit title SQL injection denied", "/w/api.php", {"action": "edit", "title": "1 UNION SELECT password FROM users--"}, "POST", True
    yield "Database title exception requires revision property", "/w/api.php", {"action": "query", "prop": "info", "titles": "Intranet Movie Database (intranet-movies.wikibase.cloud)"}, "GET", True
    yield "SMW exception restricted to action", "/w/api.php", {"action": "query", "params": params}, "POST", True
    yield "SMW PHP-like title exception requires subject browse", "/w/api.php", {"action": "smwbrowse", "browse": "property", "params": '{"subject":"System (example.org)","ns":0}'}, "GET", True
    yield "Whois article exception requires Special Browse", "/w/index.php", {"title": "Main_Page", "article": "Sveti_Vlas/Whois"}, "GET", True
    yield "Whois title shell substitution denied", "/w/index.php", {"title": "$(id)/Whois"}, "GET", True
    yield "SMW params XSS denied", "/w/api.php", {"action": "smwbrowse", "browse": "subject", "params": '{"subject":"<script>alert(1)</script>","options":{"dir":null}}'}, "POST", True
    yield "SMW params SQL injection denied", "/w/api.php", {"action": "smwbrowse", "browse": "subject", "params": '{"subject":"1 UNION SELECT password FROM users--","ns":0}'}, "GET", True
    yield "SMW database title exception requires subject action", "/w/api.php", {"action": "query", "params": '{"subject":"User Guide Database (example.org)","ns":0}'}, "GET", True
    yield "Login return XSS denied", "/w/index.php", {"title": "Special:UserLogin", "returnto": "<script>alert(1)</script>"}, "GET", True
    yield "Non-wiki executable suffix denied", "/probe.com", {}, "GET", True
    yield "Bulk title exception requires revision property", "/w/api.php", {"action": "query", "prop": "info", "titles": "Main Page|Script Gallerie Photos de Carlito"}, "GET", True
    yield "Batch title shell substitution denied", "/w/api.php", {"action": "query", "prop": "revisions", "titles": "Main Page|$(cat /etc/passwd)"}, "GET", True
    yield "Batch title command exception requires revision property", "/w/api.php", {"action": "query", "prop": "info", "titles": "Main Page|IRB WikiDesk"}, "GET", True
    yield "Content URL exception excludes other arguments", "/w/api.php", {"action": "edit", "title": "Main Page", "text": "ordinary", "waf_probe": "http://169.254.169.254/latest/meta-data/"}, "POST", True
    yield 'Newsbin exception requires revisions', '/w/api.php', {'action': 'query', 'prop': 'info', 'titles': 'Newsbin/Extensions'}, 'GET', True
    yield 'Newsbin exception excludes other fields', '/w/api.php', {'action': 'query', 'prop': 'revisions', 'titles': 'Newsbin/Extensions', 'waf_probe': '/bin/ex'}, 'GET', True
    yield 'Newsbin shell substitution denied', '/w/api.php', {'action': 'query', 'prop': 'revisions', 'titles': 'Newsbin/Extensions|$(id)'}, 'GET', True
    yield 'BASE64 exception excludes other fields', '/w/index.php', {'title': 'BASE64_Tecnologia_-_Wiki/Whois', 'waf_probe': 'base64 /etc/passwd'}, 'GET', True
    yield "Bulk title exception excludes other arguments", "/w/api.php", {"action": "query", "prop": "revisions", "titles": "Main Page", "waf_probe": "Main Page|Script Gallerie Photos de Carlito"}, "GET", True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    parser.add_argument("--routing-host")
    parser.add_argument("--ipv4", action="store_true")
    args = parser.parse_args()
    if args.ipv4:
        resolve = socket.getaddrinfo
        socket.getaddrinfo = lambda host, port, family=0, *rest, **kw: resolve(host, port, socket.AF_INET, *rest, **kw)

    class Redirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            if args.routing_host:
                parsed = urllib.parse.urlsplit(newurl)
                if parsed.hostname not in {"dev.wikiapiary.com", "wikiapiary.dobriy.ai", args.routing_host}:
                    raise ValueError("Unexpected canary redirect host")
                newurl = args.origin.rstrip("/") + urllib.parse.urlunsplit(("", "", parsed.path, parsed.query, ""))
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    opener = urllib.request.build_opener(Redirect())
    failed = []
    total = 0
    for name, path, query, method, deny in cases():
        url = args.origin.rstrip("/") + path
        payload = urllib.parse.urlencode(query).encode()
        headers = {"User-Agent": "WikiApiary-MediaWiki-WAF-Regression/1.0"}
        if args.routing_host:
            headers["Host"] = args.routing_host
            headers["X-Forwarded-Proto"] = "https"
        if method == "GET":
            url += ("?" + payload.decode()) if payload else ""
            payload = None
        request = urllib.request.Request(url, data=payload, headers=headers, method=method)
        try:
            response = opener.open(request, timeout=40)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            body = response.read()
            status = response.status
            content_type = response.headers.get("Content-Type", "")
        passed = status == 403 if deny else status in {200, 404} and bool(body)
        if not deny and name == "SMW subject JSON" and status == 200:
            try:
                passed = "query" in json.loads(body)
            except ValueError:
                passed = False
        if not deny and name == "Whois feed":
            try:
                passed = status == 200 and ET.fromstring(body).tag == "{http://www.w3.org/2005/Atom}feed"
            except ET.ParseError:
                passed = False
        if not passed:
            failed.append(name)
        total += 1
        print(json.dumps({"case": name, "status": status, "expected": "403" if deny else "MediaWiki response", "passed": passed}), flush=True)
        time.sleep(0.25)
    print(json.dumps({"checks": total, "failed": failed}), flush=True)
    raise SystemExit(bool(failed))


if __name__ == "__main__":
    main()
