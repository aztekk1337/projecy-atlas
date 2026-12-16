FROM python:3.12-slim
ARG ATLAS_BUILD_SHA
ARG ATLAS_BUILD_REF
ENV ATLAS_BUILD_SHA=${ATLAS_BUILD_SHA}
ENV ATLAS_BUILD_REF=${ATLAS_BUILD_REF}
ENV ATLAS_TEMPORARY_FILE_MODE=false
WORKDIR /app
COPY *.py requirements*.txt ./
COPY .streamlit/config.toml .streamlit/config.toml
COPY static/ static/
COPY season_clock/ season_clock/
# Install dependencies in the final filesystem layer to avoid large copies on VFS.
RUN pip install --no-cache-dir -r requirements.txt -r requirements-discord.txt && useradd --create-home --uid 10001 atlas && chmod -R a+rX /app && install -d -m 0700 -o atlas -g atlas /var/lib/atlas
USER atlas
EXPOSE 8501
CMD ["python", "-m", "streamlit", "run", "app.py", "--server.address=0.0.0.0", "--server.headless=true", "--browser.gatherUsageStats=false"]
