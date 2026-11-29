# BargainBot

BargainBot busca gangas de segunda mano a partir de alertas configurables. El primer prototipo usa anuncios simulados y muestra las coincidencias en la consola.

## Probarlo

Requiere Python 3 y usa su biblioteca estándar. Desde la carpeta del proyecto:

```powershell
python bargainbot.py examples/alerts.json examples/listings.json
```

La primera ejecución muestra la camisa Silbon talla L de 15 €. Al repetir el comando se omite el aviso porque SQLite guarda cada pareja de alerta y anuncio. Para repetir la demostración desde cero, pasa una nueva ruta con `--db`.

## Configurar alertas

Edita `examples/alerts.json` o usa tu propio archivo. Cada alerta tiene un identificador único (`id`), un texto que buscar en el título (`query`) y un precio máximo inclusivo en céntimos (`max_price_cents`). Puedes añadir filtros exactos de marca (`brand`), talla (`size`) y estado (`condition`). Los filtros de texto ignoran tildes y mayúsculas.

Para crear o retirar alertas, añade o quita sus entradas del archivo. Conserva el identificador cuando quieras mantener el historial de una alerta.

## Recibir avisos por Telegram

1. Abre [@BotFather](https://t.me/BotFather) en Telegram, escribe `/newbot` y sigue sus instrucciones. Guarda el token en privado.
2. Abre el chat con tu bot y pulsa **Iniciar**.
3. Desde la carpeta de BargainBot, ejecuta este comando en PowerShell. Pega el token cuando BargainBot te lo pida. La entrada queda oculta.

```powershell
python bargainbot.py --telegram-chats
```

4. Sustituye `TU_ID` por el número de tu chat que mostró el comando anterior.

```powershell
$env:BARGAINBOT_TELEGRAM_CHAT_ID = "TU_ID"
python bargainbot.py examples/alerts.json examples/listings.json --telegram
```

Pega el token de nuevo si BargainBot te lo pide. El aviso de prueba llega al chat privado. Telegram tiene un historial de avisos distinto al de la consola, por lo que puedes probar ambos con el mismo anuncio.

## Anuncios de Vinted

Añade `--watch 30` al comando de Telegram para volver a leer los archivos de alertas y anuncios cada 30 segundos mientras BargainBot esté abierto. Puedes detenerlo con Ctrl+C. Una futura fuente de anuncios puede actualizar el archivo de anuncios mientras el programa está en marcha.

La conexión automática con Vinted sigue pendiente. La [API oficial de Vinted Pro](https://pro-docs.svc.vinted.com/) documenta inventario y pedidos para cuentas aprobadas. La [ayuda de Vinted sobre búsquedas guardadas](https://www.vinted.es/help/5/435-como-funciona-la-suscripcion-de-busqueda) explica que las coincidencias nuevas se muestran con un contador en la aplicación.

### Revisar la búsqueda automáticamente en Edge

Con Edge instalado, instala Playwright una vez y ejecuta la búsqueda desde PowerShell en la carpeta de BargainBot.

```powershell
python -m pip install playwright
$busqueda = 'https://www.vinted.es/catalog?search_text=camisa+silbon&price_to=20&order=newest_first&currency=EUR&size_ids%5B%5D=209&brand_ids%5B%5D=475951&catalog%5B%5D=536&status_ids%5B%5D=6&status_ids%5B%5D=1'
python bargainbot.py --vinted $busqueda --vinted-edge --telegram
```

BargainBot abre una ventana nueva de Edge, guarda los anuncios visibles en la primera lectura y vuelve a comprobar la búsqueda cada dos minutos. Mantén el ordenador despierto y las ventanas de Edge y PowerShell abiertas. Para detenerlo, pulsa Ctrl+C en PowerShell.

### Probar con una página guardada desde el navegador

1. Abre una búsqueda de Vinted España con tus filtros y ordénala por los más recientes.
2. Pulsa Ctrl+S y guarda la página como HTML. Guarda el archivo como `vinted.html` en la carpeta de BargainBot.
3. Ejecuta estas dos líneas en PowerShell y pega el enlace completo de la búsqueda cuando te lo pida.

```powershell
$busqueda = Read-Host "Pega el enlace de la busqueda de Vinted"
python bargainbot.py --vinted $busqueda --vinted-html .\vinted.html --telegram
```

La primera lectura guarda los enlaces existentes. Para probar otra lectura, actualiza la misma búsqueda, guarda la página otra vez y repite la segunda línea. Los avisos se generan a partir de los enlaces presentes en el HTML guardado. Si tu navegador guarda archivos adicionales de la página, BargainBot solo necesita el archivo HTML.

## Ejecutarlo en un servidor privado

En un servidor con Docker y Compose, copia los archivos del proyecto y crea allí un archivo `.env` con estas tres variables. Pega el token activo y el ID de chat directamente en el servidor. El archivo se excluye de Git y de la imagen.

```dotenv
BARGAINBOT_TELEGRAM_TOKEN=REEMPLAZAR
BARGAINBOT_TELEGRAM_CHAT_ID=REEMPLAZAR
BARGAINBOT_VINTED_URL='https://www.vinted.es/catalog?search_text=camisa+silbon&price_to=20&order=newest_first&currency=EUR&size_ids%5B%5D=209&brand_ids%5B%5D=475951&catalog%5B%5D=536&status_ids%5B%5D=6&status_ids%5B%5D=1'
```

```sh
docker compose up -d --build
docker compose logs -f bargainbot
```

El servicio revisa la búsqueda cada dos minutos mientras el servidor esté activo. Docker vuelve a arrancarlo si se detiene y el volumen conserva los anuncios vistos entre reinicios. Funciona como un proceso privado sin puertos publicados. Revisa primero si desde ese servidor se pueden leer los anuncios, ya que la prueba anterior se hizo en Edge en el ordenador local.

## Ejecutarlo con GitHub Actions

En la rama principal de un repositorio público, sube el código y el archivo `.github/workflows/bargainbot.yml`. Excluye los archivos SQLite locales. En **Settings → Secrets and variables → Actions**, configura estos valores:

| Tipo | Nombre | Valor |
| --- | --- | --- |
| Secreto | `BARGAINBOT_TELEGRAM_TOKEN` | Token activo de BotFather |
| Secreto | `BARGAINBOT_TELEGRAM_CHAT_ID` | ID del chat que recibió el aviso de prueba |
| Variable | `BARGAINBOT_VINTED_URL` | Enlace completo de la búsqueda filtrada |

En **Actions → BargainBot**, pulsa **Run workflow**. La primera lectura correcta registra los anuncios existentes. Después activa las revisiones programadas creando la variable `BARGAINBOT_SCHEDULE` con valor `enabled`. GitHub programa una comprobación cada cinco minutos y puede retrasarla. El historial se conserva en la caché de Actions y vuelve a inicializarse si GitHub elimina esa caché.
