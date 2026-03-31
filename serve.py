#!/usr/bin/env python3
import os, sys
from http.server import HTTPServer, SimpleHTTPRequestHandler

port = int(os.environ.get("PORT", 3457))
os.chdir("/Users/kristianlind/Documents/core-gantt")

class Handler(SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print(fmt % args, flush=True)

HTTPServer(("", port), Handler).serve_forever()
