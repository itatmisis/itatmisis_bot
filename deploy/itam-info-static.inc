location ^~ /_next/static/ {
    alias /var/lib/itam-static/info/assets/;
    # The archive keeps earlier releases available. A new release may reach the
    # running app before its assets have been copied into the archive.
    error_page 404 = @itam_info_static_fallback;
    add_header Cache-Control "public, max-age=31536000, immutable";
    add_header X-Content-Type-Options nosniff always;
}

location @itam_info_static_fallback {
    # No URI suffix: preserve the original /_next/static/ path and query string.
    proxy_pass http://127.0.0.1:8101;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    # Never inherit an immutable policy from an upstream error response. Archive
    # hits keep their long cache lifetime; recovery responses can be rechecked.
    proxy_hide_header Cache-Control;
    proxy_hide_header Expires;
    add_header Cache-Control "no-store" always;
    add_header X-Content-Type-Options nosniff always;
}
