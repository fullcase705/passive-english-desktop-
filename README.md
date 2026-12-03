# English, quietly 🇬🇧

Una app de escritorio para Windows que te ayuda a aprender inglés mientras usas el PC. Copia una frase, revísala cuando quieras y guarda vocabulario para repasarlo con repetición espaciada.

## Qué incluye este MVP

- **Observación del portapapeles opcional**: está apagada al iniciar. Al activarla, la app lee el portapapeles localmente y carga texto nuevo; no graba pantalla ni teclado.
- **Análisis bajo demanda**: el texto solo se envía a un servicio externo si pulsas **Analyze copied text** y configuras un endpoint. El endpoint debe aceptar el formato OpenAI Chat Completions; consulta la documentación actual de tu proveedor.
- **API key en memoria**: se solicita dentro de la app y no se guarda en la base de datos. También puede leerse de `OPENAI_API_KEY` al iniciar.
- **Vocabulario y repasos locales**: SQLite en `english_quietly.sqlite3`; los repasos se programan con intervalos crecientes.
- Sin servicio externo configurado, la app no envía datos. La selección de endpoint y modelo es manual; no se presupone una URL concreta de FreeLLMAPI.

## Ejecutar en Windows

1. Instala Python 3.10 o posterior desde [python.org](https://www.python.org/downloads/). En el instalador marca **Add Python to PATH**.
2. Descarga/clona este repositorio y abre PowerShell en su carpeta.
3. Instala la dependencia y ejecuta:

```powershell
py -m pip install -r requirements.txt
py app.py
```

Tkinter normalmente viene incluido con Python para Windows.

## Configurar FreeLLMAPI u otro proveedor

En **AI service (optional)** introduce el URL completo de chat completions compatible con OpenAI, el identificador de modelo que indique el proveedor y tu API key. Confirma los datos en la documentación vigente de ese servicio. La app exige HTTPS y no guarda la clave. FreeLLMAPI no se configura automáticamente porque su URL, autenticación y compatibilidad pueden cambiar.

> El texto copiado puede contener información privada. La app lo mantiene local hasta que pulses analizar; al hacerlo, se transmite al proveedor configurado. No copies ni envíes contraseñas, datos personales o información confidencial.

## Privacidad y almacenamiento

La base local se crea junto a `app.py`. No incluye sincronización ni telemetría. Desactiva **Watch clipboard** cuando no quieras que la app observe cambios del portapapeles. Para borrar tu biblioteca, cierra la app y elimina `english_quietly.sqlite3`.

## Limitaciones conocidas

- Requiere Windows con entorno gráfico; el portapapeles puede no estar disponible en sesiones remotas o sin escritorio interactivo.
- El proveedor debe devolver una respuesta compatible con `choices[0].message.content` y seguir la instrucción JSON. La app muestra un error si el formato no coincide.
- Este es un MVP: no incluye instalador, icono de bandeja ni análisis automático en segundo plano.
