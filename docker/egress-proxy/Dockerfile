FROM alpine:3.22

RUN apk add --no-cache squid

COPY squid.conf /etc/squid/squid.conf
COPY allowed_hosts.txt /etc/squid/allowed_hosts.txt

EXPOSE 3128
USER squid
CMD ["squid", "-N", "-f", "/etc/squid/squid.conf"]
