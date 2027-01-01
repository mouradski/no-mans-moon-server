# Le serveur : deux fichiers Python, sans rien à installer. Il tourne sans aucun droit et n'écrit que le registre de sa Lune, dans /donnees.
FROM python:3.13-alpine
COPY serveur.py lune.py /
RUN mkdir /donnees && chown 65534:65534 /donnees
VOLUME /donnees
USER 65534:65534
EXPOSE 7788
HEALTHCHECK --interval=60s --timeout=5s CMD ["python3", "-I", "-c", "import socket; socket.create_connection(('127.0.0.1', 7788), 3).close()"]
ENTRYPOINT ["python3", "-I", "-B", "/serveur.py"]
