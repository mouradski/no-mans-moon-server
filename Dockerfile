# Le serveur est un seul fichier Python, sans rien à installer. Il n'écrit rien et tourne sans aucun droit.
FROM python:3.13-alpine
COPY serveur.py /serveur.py
USER 65534:65534
EXPOSE 7788
HEALTHCHECK --interval=60s --timeout=5s CMD ["python3", "-I", "-c", "import socket; socket.create_connection(('127.0.0.1', 7788), 3).close()"]
ENTRYPOINT ["python3", "-I", "-B", "/serveur.py"]
