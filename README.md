# CheckIN

CheckIN nació como un proyecto escolar para evaluar cuestionarios a partir de fotos. Puedes subir imágenes JPG o PNG, seleccionar cuál verificar o capturar una hoja con la cámara. La aplicación extrae el texto, identifica las preguntas y sus respuestas y guarda la evaluación con la imagen. La nota va de 1 a 5.

## Probar la demostración

Requiere Python 3.11 o posterior. Desde PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:CHECKIN_DEMO = "1"
.\.venv\Scripts\python.exe textExtract.py
```

Abre [http://127.0.0.1:5000](http://127.0.0.1:5000), carga una imagen JPG o PNG y pulsa **Verificar**. El modo demo devuelve una evaluación fija para mostrar el flujo y guarda sus resultados en `instance/demo/`. La cámara requiere permiso del navegador y funciona en localhost o HTTPS.

En CMD, activa la demo con `set "CHECKIN_DEMO=1"`. Si el servidor ya estaba ejecutándose al actualizar el código, detenlo con `Ctrl+C`, vuelve a instalar las dependencias y arráncalo de nuevo.

## Activar la evaluación real

Detén el servidor y configura las variables en la misma sesión de PowerShell. Sustituye los valores de ejemplo por tus credenciales.

```powershell
$env:CHECKIN_DEMO = "0"
$env:AZURE_VISION_ENDPOINT = "https://tu-recurso.cognitiveservices.azure.com"
$env:AZURE_VISION_KEY = "tu-clave-de-azure"
$env:OPENAI_API_KEY = "tu-clave-de-openai"
# Opcional: $env:OPENAI_MODEL = "gpt-4.1-mini"
.\.venv\Scripts\python.exe textExtract.py
```

Azure Vision Read 3.2 recibe la imagen para reconocer texto impreso o manuscrito. OpenAI Responses recibe la transcripción y genera una respuesta de referencia breve y un veredicto por pregunta. Para datos que cambian, como precios o cargos vigentes, se busca información pública según la fecha de la pregunta o la fecha de evaluación. Las fuentes disponibles aparecen junto a la referencia.

## Resultados y exportación

- Cada pregunta por revisar aporta 0.5 de 1 punto a la nota provisional. Abre la pregunta en **Resultados** y guarda 0, 0.5 o 1 para actualizar la calificación.
- **Regenerar referencia** usa el enunciado guardado de una pregunta en una evaluación real y conserva la nota y las calificaciones manuales.
- **Eliminar informe** borra un informe y su imagen guardada tras la confirmación.
- **Limpiar historial local** elimina los informes y sus imágenes guardadas tras la confirmación.
- **Ahorro estimado** = preguntas evaluadas × tiempo manual supuesto por pregunta − tiempo de procesamiento. El valor inicial de 60 segundos por pregunta es editable. El porcentaje expresa la diferencia con respecto al total manual estimado.
- En una evaluación real se mide el tiempo del OCR y la IA desde el servidor. El cálculo incluye las evaluaciones con nota y tiempo registrado. El escenario demo usa 15 segundos de procesamiento por pregunta como supuesto ilustrativo.
- **Descargar respuestas en Excel** genera un archivo `.xlsx` con una fila por pregunta, incluyendo ambas respuestas, el veredicto, la explicación y la calificación cuando está disponible. Los informes de formato libre se incluyen en otra hoja.

## Estructura

- `textExtract.py` inicia el servidor Flask.
- `checkin/routes.py` valida las imágenes y expone las rutas de evaluación e historial.
- `checkin/providers.py` contiene las integraciones de OCR y generación de texto.
- `checkin/evaluation.py` aplica los criterios y calcula la nota.
- `checkin/history.py` guarda las evaluaciones, vincula cada imagen y lee los informes escolares guardados en `historial/`.
- `checkin/excel.py` genera la descarga de Excel.
- `templates/index.html` y `static/js/` contienen la interfaz y separan cámara, solicitudes e historial.

La ejecución está pensada para uso local. Las imágenes y sus evaluaciones se guardan en disco. El historial local y las credenciales quedan excluidos del código publicable mediante `.gitignore`. La captura admite cada hoja de forma individual.

## Publicación en GitHub

Publica los archivos del proyecto, `README.md`, `requirements.txt` y `.gitignore`. El historial, los archivos de demostración generados, las descargas de respuestas, el entorno virtual y el archivo local de prototipos se excluyen mediante `.gitignore`. Revisa los archivos preparados con `git status --short` antes del primer commit.

## Pruebas

Ejecuta `.\.venv\Scripts\python.exe -m unittest -v test_checkin` para comprobar la demo, la calificación, la validación de archivos y la compatibilidad del historial. Las pruebas usan servicios simulados y un directorio de datos aislado.

## Licencia

CheckIN se distribuye bajo la [licencia MIT](LICENSE).
