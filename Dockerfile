FROM python:3.11-slim

WORKDIR /app

ENV PYTHONPATH=/app

# Install git in case git operations are needed inside the container
RUN apt-get update && apt-get install -y git && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir uv

COPY requirements.txt .
RUN uv pip install --system --no-cache -r requirements.txt

COPY . .

# Fail fast if core workflow or app modules cannot be imported
RUN python -c "from workflow.graph import workflow_graph; print('workflow graph OK:', type(workflow_graph).__name__)"
RUN python -c "from server.app import app; print('server app OK:', app.title)"

EXPOSE 7860

CMD ["uvicorn", "server.app:app", "--host", "0.0.0.0", "--port", "7860"]
