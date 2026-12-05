server {
    listen 443 ssl;
    http2 on;
    server_name _;
    ssl_certificate /etc/nginx/certs/cert.pem;
    ssl_certificate_key /etc/nginx/certs/key.pem;
    client_max_body_size 30m;

    location / {
        proxy_pass http://daftar;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto https;
        # Test only: each simulated visitor sends its own address, so per-visitor rate limits behave as in production.
        proxy_set_header X-Forwarded-For $http_x_forwarded_for;
    }
}
