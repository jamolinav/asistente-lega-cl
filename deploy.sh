APP=ai-assist-attorney
RG=$(az webapp list --query "[?name=='$APP'].resourceGroup | [0]" -o tsv)

zip -r /tmp/app.zip . \
  -x ".git/*" ".venv/*" "venv/*" "storage/*" "**/__pycache__/*" "*.pyc" \
     "reportes/*" "*.sqlite3" "auditoria*.csv" "comparacion*.html" "correo*.html"
az webapp deploy -g $RG -n $APP --src-path /tmp/app.zip --type zip
az webapp log tail -g $RG -n $APP        # mira el arranque: migrate, collectstatic, gunicorn