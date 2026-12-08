FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py ./
COPY .streamlit/config.toml .streamlit/config.toml
COPY static/ static/
COPY season_clock/ season_clock/
RUN useradd --create-home --uid 10001 atlas
USER atlas
EXPOSE 8501
CMD ["python", "-m", "streamlit", "run", "app.py", "--server.address=0.0.0.0", "--server.headless=true", "--browser.gatherUsageStats=false"]
