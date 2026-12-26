gzip on;
gzip_vary on;
gzip_comp_level 6;
gzip_min_length 1024;
gzip_proxied any;
gzip_types application/json text/css application/javascript text/javascript image/svg+xml font/woff2;
access_log /var/log/nginx/itam-community-access.log itam_community_timing;

location = /community {
    error_log /dev/null crit;
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    add_header Referrer-Policy "no-referrer" always;
    return 301 /community/app/;
}

location = /community/ {
    error_log /dev/null crit;
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    add_header Referrer-Policy "no-referrer" always;
    return 301 /community/app/;
}

location = /community/app-v2 {
    error_log /dev/null crit;
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    add_header Cache-Control "no-store" always;
    add_header Referrer-Policy "no-referrer" always;
    return 302 /community/app-v2/$is_args$args;
}

location ^~ /community/app-v2/assets/ {
    error_log /dev/null crit;
    rewrite ^/community/app-v2/(.*)$ /community/app/$1 last;
}

location ^~ /community/app-v2/ {
    error_log /dev/null crit;
    rewrite ^/community/app-v2(/.*)$ /app$1 break;
    proxy_pass http://itam_community_shell;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Request-ID $request_id;
    proxy_hide_header Referrer-Policy;
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    add_header Referrer-Policy "no-referrer" always;
    proxy_read_timeout 30s;
    proxy_next_upstream error timeout http_502 http_503 http_504;
    proxy_next_upstream_tries 2;
}

location = /community/app/ {
    error_log /dev/null crit;
    rewrite ^/community(/.*)$ $1 break;
    proxy_pass http://itam_community_shell;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Request-ID $request_id;
    proxy_set_header If-None-Match "";
    proxy_set_header If-Modified-Since "";
    proxy_hide_header Cache-Control;
    proxy_hide_header ETag;
    proxy_hide_header Last-Modified;
    proxy_hide_header Referrer-Policy;
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    add_header Cache-Control "no-store, max-age=0, must-revalidate" always;
    add_header Referrer-Policy "no-referrer" always;
    proxy_read_timeout 30s;
    proxy_next_upstream error timeout http_502 http_503 http_504;
    proxy_next_upstream_tries 2;
}

location = /community/app/credit.html {
    error_log /dev/null crit;
    rewrite ^/community(/.*)$ $1 break;
    proxy_pass http://itam_community_shell;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Request-ID $request_id;
    proxy_set_header If-None-Match "";
    proxy_set_header If-Modified-Since "";
    proxy_hide_header Cache-Control;
    proxy_hide_header ETag;
    proxy_hide_header Last-Modified;
    proxy_hide_header Referrer-Policy;
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    add_header Cache-Control "no-store, max-age=0, must-revalidate" always;
    add_header Referrer-Policy "no-referrer" always;
    proxy_read_timeout 30s;
    proxy_next_upstream error timeout http_502 http_503 http_504;
    proxy_next_upstream_tries 2;
}

location = /community/app/boot-recovery.js {
    error_log /dev/null crit;
    rewrite ^/community(/.*)$ $1 break;
    proxy_pass http://itam_community_shell;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Request-ID $request_id;
    proxy_hide_header Cache-Control;
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    add_header Cache-Control "no-store, max-age=0, must-revalidate" always;
    proxy_next_upstream error timeout http_502 http_503 http_504;
    proxy_next_upstream_tries 2;
}

location = /community/app/telegram-bootstrap.js {
    error_log /dev/null crit;
    rewrite ^/community(/.*)$ $1 break;
    proxy_pass http://itam_community_shell;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Request-ID $request_id;
    proxy_hide_header Cache-Control;
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    add_header Cache-Control "no-store, max-age=0, must-revalidate" always;
    proxy_next_upstream error timeout http_502 http_503 http_504;
    proxy_next_upstream_tries 2;
}

location = /community/app/telegram-web-app.js {
    error_log /dev/null crit;
    rewrite ^/community(/.*)$ $1 break;
    proxy_pass http://itam_community_shell;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Request-ID $request_id;
    proxy_hide_header Cache-Control;
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    add_header Cache-Control "no-cache" always;
    proxy_next_upstream error timeout http_502 http_503 http_504;
    proxy_next_upstream_tries 2;
}

location = /community/app/assets/index.js {
    error_log /dev/null crit;
    rewrite ^/community(/.*)$ $1 break;
    proxy_pass http://itam_community_shell;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_hide_header Cache-Control;
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    add_header Cache-Control "no-store, max-age=0, must-revalidate" always;
    proxy_next_upstream error timeout http_502 http_503 http_504;
    proxy_next_upstream_tries 2;
}

location = /community/app/assets/index.css {
    error_log /dev/null crit;
    rewrite ^/community(/.*)$ $1 break;
    proxy_pass http://itam_community_shell;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_hide_header Cache-Control;
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    add_header Cache-Control "no-store, max-age=0, must-revalidate" always;
    proxy_next_upstream error timeout http_502 http_503 http_504;
    proxy_next_upstream_tries 2;
}

location = /community/app/assets/AdminView.js {
    error_log /dev/null crit;
    rewrite ^/community(/.*)$ $1 break;
    proxy_pass http://itam_community_shell;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_hide_header Cache-Control;
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    add_header Cache-Control "no-store, max-age=0, must-revalidate" always;
    proxy_next_upstream error timeout http_502 http_503 http_504;
    proxy_next_upstream_tries 2;
}

location ^~ /community/app/assets/ {
    error_log /dev/null crit;
    alias /var/lib/itam-static/community/assets/;
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    add_header Cache-Control "public, max-age=31536000, immutable";
    add_header Access-Control-Allow-Origin "*" always;
    add_header X-Content-Type-Options nosniff always;
}

location ^~ /community/ {
    error_log /dev/null crit;
    client_max_body_size 21m;
    rewrite ^/community(/.*)$ $1 break;
    proxy_pass http://itam_community_api;
    proxy_http_version 1.1;
    proxy_set_header Connection "";
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Request-ID $request_id;
    proxy_connect_timeout 1s;
    proxy_read_timeout 11s;
    proxy_next_upstream error timeout http_502;
    proxy_next_upstream_timeout 10s;
    proxy_next_upstream_tries 2;
}
