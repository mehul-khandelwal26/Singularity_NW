FROM python:3.13-slim
WORKDIR /app
COPY data/__init__.py data/share_basis.py ./data/
COPY backtester/*.py ./backtester/
COPY strategy/main.py ./strategy/
RUN python -m strategy.main --help
RUN python -m backtester.main --help
