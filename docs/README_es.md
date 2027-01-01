<p align="center">
  <img src="images/tapmap-logo.svg" alt="Logotipo de TapMap" width="100">
</p>

<div align="center">

# TapMap

[![Última versión](https://img.shields.io/github/v/release/olalie/tapmap)](https://github.com/olalie/tapmap/releases) [![Plataformas](https://img.shields.io/badge/platforms-Windows%20%7C%20Linux%20%7C%20macOS-blue)](https://github.com/olalie/tapmap/releases) [![Descargas](https://img.shields.io/github/downloads/olalie/tapmap/total?color=blue)](https://github.com/olalie/tapmap/releases/latest) [![Descargas de Docker](https://img.shields.io/docker/pulls/olalie/tapmap)](https://hub.docker.com/r/olalie/tapmap) [![Licencia](https://img.shields.io/github/license/olalie/tapmap?cacheSeconds=0)](https://github.com/olalie/tapmap/blob/main/LICENSE)

**Descubre qué aplicaciones de tu equipo se conectan y adónde, en un mapa del mundo en tiempo real.**

[Descargas](#plataformas-y-descargas) · [Funciones](#qué-muestra-tapmap) · [Documentación](#documentación) · [Sitio web](https://tip.no/tapmap)

<details>
<summary>🌐 Español</summary>

[English](../README.md) · **Español** · [简体中文](README_zh-CN.md)

</details>

[![Demostración de TapMap](images/tapmap_teaser.webp)](https://youtu.be/uNmgKK6XRPY)

[Ver la demostración completa (2:22)](https://youtu.be/uNmgKK6XRPY)

TapMap en los medios: [How-To Geek](https://www.howtogeek.com/this-self-hosted-global-map-revealed-how-my-network-connects-to-the-outside-world/) • [MakeUseOf](https://www.makeuseof.com/i-put-my-computers-internet-traffic-on-map-didnt-expect-what-found/) • [Help Net Security](https://www.helpnetsecurity.com/2026/11/18/tapmap-network-map-open-source/) • [kode24](https://www.kode24.no/artikkel/da-pc-en-min-begynte-a-tegne-linjer-til-kina/263807) • [AI Heartland](https://ai-heartland.com/tool/tapmap-network-visualizer/)

</div>

Muchas aplicaciones se comunican con servicios de internet en segundo plano sin que te des cuenta. Algunas conexiones son las que cabría esperar. Otras pueden sorprenderte.

TapMap muestra qué aplicaciones están conectadas, sus editores y su estado de verificación cuando esa información está disponible, así como las direcciones IP remotas, los operadores de red y las ubicaciones geográficas aproximadas.

Además del mapa en tiempo real, TapMap mantiene un historial de actividad de los últimos 30 días que se actualiza continuamente, lo que te ayuda a comprender la actividad de red habitual de tu equipo y te avisa de nuevas conexiones significativas.

Gratuito y de código abierto. Se ejecuta localmente. Sin telemetría. No requiere una cuenta. Disponible para Windows, macOS y Linux, con soporte para Docker en Linux.

Es una herramienta para conocer mejor la actividad de tu red, no un cortafuegos ni una suite de seguridad completa. Hace visible la actividad de red y facilita su exploración.

¿Quieres dar las gracias? Haz clic en la ⭐ en la parte superior de la página.

---

## Inicio rápido

#### Escritorio

Elige un método de instalación para tu plataforma.

**Windows**

Instala con WinGet:

    winget install --id TipTeknologiiPraksisAS.TapMap -e

También puedes descargar y ejecutar el instalador para Windows desde la [última versión](https://github.com/olalie/tapmap/releases/latest).

Antes de actualizar, cierra TapMap desde el icono de la bandeja del sistema.

**macOS**

Instala con Homebrew:

    brew install --cask tapmap

También puedes descargar la imagen `.dmg` correspondiente desde la [última versión](https://github.com/olalie/tapmap/releases/latest), abrirla y arrastrar **TapMap** a **Aplicaciones**.

**Linux**

Descarga e instala el paquete `.deb` desde la [última versión](https://github.com/olalie/tapmap/releases/latest).

#### Docker (solo en un host Linux)

    docker run --rm \
    --network host \
    -v ~/tapmap-data:/data \
    -e TAPMAP_IN_DOCKER=1 \
    olalie/tapmap:latest

De forma predeterminada, los nombres de las aplicaciones no están disponibles en Docker.

Para obtener información sobre la configuración de Docker, las actualizaciones, la visibilidad de los procesos y el uso de Docker Compose, consulta [Docker](https://olalie.github.io/tapmap/docker/).

---

## Qué muestra TapMap

- **Mapa del mundo en tiempo real:** Consulta los servicios a los que se conecta tu equipo y sus ubicaciones aproximadas. Las ubicaciones cercanas se resaltan en amarillo.
- **Información de las aplicaciones:** Consulta qué aplicaciones utilizan cada operador de red, con información sobre el editor y el estado de verificación por parte del sistema operativo cuando esté disponible.
- **Historial y análisis de actividad:** Consulta tus aplicaciones, operadores de red, países y puertos más frecuentes, con un historial de 30 días para cada uno. El informe diario de actividad (Daily Activity Report) añade patrones de uso de las aplicaciones, análisis de proveedores y cronologías de actividad.
- **Conexiones significativas y notificaciones:** Consulta el historial de nuevas aplicaciones, países, operadores de red y puertos, así como de verificaciones fallidas. Recibe avisos de nuevos eventos de Significant Connections en tu escritorio o mediante MQTT.
- **Detalles de red:** Examina los puertos locales abiertos (TCP LISTEN y UDP bound), los servicios LAN y LOCAL con conexiones establecidas y los servicios públicos sin datos de geolocalización.

Todos los datos de las conexiones de red monitorizadas se recopilan localmente en tu equipo.

---

## Cómo se usa

- Pasa el cursor sobre los marcadores del mapa para ver un resumen de las conexiones en esa ubicación
- Haz clic en los marcadores del mapa para ver información detallada de las aplicaciones
- Activa **Technical details (T)** (detalles técnicos) en el menú para mostrar rutas de archivos ejecutables, procesos, PID, firmas y otros datos técnicos
- Abre el menú de la esquina superior izquierda para acceder a Insights (análisis) y a las herramientas de red
- Abre el informe diario de actividad (Daily Activity Report) con **D**
- Abre Significant Connections (conexiones significativas) con **S**
- Haz clic en las entradas de Insights para ver su historial de 30 días. Al seleccionar un país, también se amplía esa zona del mapa

---

## Insights e informe diario de actividad (Daily Activity Report)

TapMap mantiene un historial de actividad de red de los últimos 30 días que se actualiza continuamente y te ayuda a comprender qué actividad es habitual, nueva, recurrente o inusual.

El panel Insights muestra tus aplicaciones, operadores de red (ASN), países y puertos más frecuentes (Top 5+, incluidos los empates).

- Haz clic en una entrada para ver su historial de 30 días: última detección, primera actividad registrada y días de actividad
- Haz clic en un país para abrir su historial y acercar el mapa a ese país. Vuelve a hacer clic en el país seleccionado para borrar la selección

El informe diario de actividad ofrece un resumen más amplio de la actividad reciente:

- Patrones de recurrencia de las aplicaciones (vistas una sola vez, ocasionales, recurrentes y estables)
- Análisis de la concentración de proveedores
- Visualización de la actividad por país
- Registros de actividad generados con cronologías detalladas

El mapa muestra las conexiones observadas desde que se inició TapMap o desde la última vez que se borró la caché. El periodo de conservación de la caché puede limitar ese intervalo. Insights y el informe diario de actividad utilizan los datos recopilados durante los últimos 30 días.

Para crear un historial de actividad completo, mantén TapMap en ejecución mientras utilizas el sistema. Se recomienda que se ejecute automáticamente al iniciar el sistema.

---

## Significant Connections y notificaciones

Significant Connections registra nuevas aplicaciones, países, operadores de red y puertos remotos, así como las verificaciones fallidas de aplicaciones.

Abre **Significant Connections** desde el menú **INSIGHTS** o pulsa **S** para ver hasta 500 eventos recientes.

Las notificaciones de escritorio están activadas de forma predeterminada en Windows, Linux y macOS. Utiliza **Notifications (N)** en el menú **INSIGHTS** para activarlas o desactivarlas. De forma predeterminada, las notificaciones comienzan tras 7 días con actividad registrada en Insights. Los eventos de Significant Connections se registran durante este periodo de aprendizaje. En Docker, en cambio, las notificaciones se escriben en el registro del contenedor.

TapMap puede publicar nuevos eventos de Significant Connections en un broker MQTT. Ejecuta el asistente de configuración para establecer la conexión:

    tapmap --configure-mqtt

Consulta [MQTT](https://olalie.github.io/tapmap/mqtt/) para obtener más información.

---

## Cómo funciona

El mapa en tiempo real de TapMap sigue un proceso local sencillo:

    lectura de sockets → extracción de IP → consulta GeoIP → visualización en el mapa

Utiliza:

- `psutil` (Windows y Linux) o `lsof` (macOS) para leer las conexiones de red activas
- Metadatos y mecanismos de verificación del sistema operativo para identificar y verificar aplicaciones
- Bases de datos GeoIP para la geolocalización de direcciones IP
- Dash y Plotly para mostrar un mapa del mundo interactivo

---

## Cómo se ejecuta

TapMap se ejecuta localmente como servidor web y abre tu navegador:

http://127.0.0.1:8050/

Si no se abre automáticamente, introduce la dirección de forma manual.

TapMap sigue ejecutándose después de cerrar la pestaña o la ventana del navegador. Utiliza el icono de la bandeja del sistema (en la barra de menús de macOS) para abrir o cerrar TapMap.

**Run TapMap automatically** (ejecutar TapMap automáticamente) pone en marcha TapMap al iniciar sesión. Esta opción está activada de forma predeterminada tras una instalación nueva y puede modificarse desde el menú **TOOLS**. Cuando se inicia automáticamente, TapMap se ejecuta en segundo plano sin abrir el navegador.

La bandeja del sistema y el inicio automático están disponibles para las instalaciones de escritorio, no para Docker.

TapMap funciona con la configuración predeterminada.

Para personalizar la configuración, consulta [Variables de entorno](https://olalie.github.io/tapmap/environment-variables/), incluidas las [variables de entorno persistentes](https://olalie.github.io/tapmap/environment-variables/#persistent-environment-variables).

Si ejecutas TapMap desde el código fuente, también puedes ajustar la configuración en `config.py`.

---

## Bases de datos GeoIP

TapMap utiliza bases de datos GeoIP para mostrar las ubicaciones en el mapa.

TapMap instala automáticamente DB-IP Lite si al iniciarse no encuentra un par válido de bases de datos GeoIP. MaxMind GeoLite2 también está disponible como proveedor alternativo.

La instalación, las actualizaciones, el cambio de proveedor y la instalación manual se explican en [GeoIP Database Management (gestión de bases de datos GeoIP)](https://olalie.github.io/tapmap/geodb-management/).

---

## Documentación

Documentación adicional (en inglés):

- [Información de las aplicaciones](https://olalie.github.io/tapmap/application-information/)
- [Gestión de bases de datos GeoIP](https://olalie.github.io/tapmap/geodb-management/)
- [Variables de entorno](https://olalie.github.io/tapmap/environment-variables/)
- [Notificaciones de escritorio](https://olalie.github.io/tapmap/desktop-notifications/)
- [MQTT](https://olalie.github.io/tapmap/mqtt/)
- [Docker](https://olalie.github.io/tapmap/docker/)
- [Guía de compilación](https://olalie.github.io/tapmap/build/)
- [Pruebas del backend](https://olalie.github.io/tapmap/backend-testing/)
- [Política de privacidad](https://olalie.github.io/tapmap/privacy/)

---

## Interfaz

#### Vista principal

Mapa del mundo interactivo con conexiones en tiempo real, información de las aplicaciones, estado de verificación por parte del sistema operativo, Insights y acceso rápido a las funciones principales.

![Vista principal](images/menu_and_insights.png)

#### Información de las aplicaciones

Pasa el cursor sobre los marcadores del mapa para ver un resumen de las conexiones en esa ubicación. Haz clic en un marcador para ver información adicional de las aplicaciones o activa **Technical details (T)** para consultar rutas de archivos ejecutables, procesos, PID, firmas y otros datos técnicos. Esta opción se aplica a la información emergente de los marcadores, las ventanas de detalles del mapa y Unmapped public services (servicios públicos no representados en el mapa).

![Información de las aplicaciones](images/application_info.png)

#### Informe diario de actividad (Daily Activity Report)
Análisis histórico de aplicaciones, proveedores, países y patrones de actividad observados durante los últimos 30 días.

![Informe diario de actividad](images/daily_activity_report.png)

#### Gestión de bases de datos GeoIP (GeoIP Database Management)

<details>
<summary>Mostrar captura de pantalla</summary>

Instala y actualiza bases de datos GeoIP, cambia de proveedor y comprueba el estado de las bases de datos.

![Gestión de bases de datos GeoIP](images/geoip_db_mgt.png)

</details>

#### Puertos abiertos (Open ports)

<details>
<summary>Mostrar captura de pantalla</summary>

Consulta los puertos locales TCP en escucha y UDP vinculados, incluidos los procesos y servicios correspondientes.

![Puertos abiertos](images/open-ports.png)

</details>

#### Servicios no representados en el mapa (Unmapped public services)

<details>
<summary>Mostrar captura de pantalla</summary>

Examina las conexiones que no se han podido geolocalizar y que, por tanto, no aparecen en el mapa.

![Servicios no representados en el mapa](images/unmapped-services.png)

</details>

---

## Atajos de teclado

<details>
<summary>Mostrar atajos de teclado</summary>

| Tecla | Acción |
|-----|--------|
| D   | Informe diario de actividad (Daily Activity Report) |
| I   | Mostrar u ocultar el panel Insights |
| S   | Significant Connections (conexiones significativas) |
| N   | Activar o desactivar las notificaciones (Notifications, menú abierto) |
| U   | Servicios públicos no representados en el mapa (Unmapped public services) |
| L   | Servicios LAN/LOCAL con conexiones establecidas (LAN/LOCAL services) |
| O   | Puertos abiertos (Open ports) |
| G   | Gestión de bases de datos GeoIP (GeoIP Database Management) |
| R   | Ejecutar TapMap automáticamente (Run TapMap automatically, menú abierto) |
| E   | Exportar la caché (Export cache) |
| C   | Borrar la caché (Clear cache) |
| H   | Ayuda (Help) |
| A   | Acerca de (About) |
| Z   | Ajustar el mapa a las conexiones (Fit connections) |
| T   | Activar o desactivar Technical details |
| X   | Salir (Exit) |
| ESC | Cerrar ventana |

</details>

---

## Privacidad

TapMap procesa localmente en tu equipo los datos de las conexiones de red que monitoriza y utiliza bases de datos GeoIP locales para la geolocalización. No envía datos de telemetría ni de analítica y no requiere una cuenta.

Si configuras las notificaciones MQTT, TapMap publica nuevos eventos de Significant Connections en el broker MQTT que elijas.

Algunas funciones utilizan internet de forma predeterminada:

- **Tu ubicación:** TapMap utiliza un servicio de consulta de IP pública para estimar tu ubicación en el mapa. Para evitarlo, [configura tu ubicación manualmente](https://olalie.github.io/tapmap/environment-variables/).
- **Bases de datos GeoIP:** TapMap descarga DB-IP Lite al iniciarse si no encuentra un par válido de bases de datos.
- **Datos del mapa:** Tu navegador descarga un mapa del mundo genérico desde la red de distribución de contenidos de Plotly (`cdn.plot.ly`). La solicitud no contiene datos de las conexiones monitorizadas, pero expone los metadatos habituales de una solicitud web, incluida tu dirección IP.

Para obtener más información, consulta [PRIVACY.md](../PRIVACY.md).

---

## Plataformas y descargas

Descarga la [última versión](https://github.com/olalie/tapmap/releases/latest).

Descargas disponibles:

- Instalador para Windows (x64)
- Linux (.deb, amd64)
- macOS (Apple Silicon)
- macOS (Intel)
- Imagen de Docker (linux/amd64 y linux/arm64), desde [Docker Hub](https://hub.docker.com/r/olalie/tapmap)

Las versiones de Windows y macOS están firmadas digitalmente por TIP Teknologi i Praksis AS. Las versiones de macOS también están notarizadas por Apple.

Probado en:

- Windows 11
- Ubuntu
- macOS (Apple Silicon)

Las pruebas realizadas por la comunidad han confirmado la compatibilidad con otras plataformas y arquitecturas.

Opciones de línea de comandos:

    tapmap --help

    tapmap --version
    tapmap -v

    tapmap --no-browser

    tapmap --configure-mqtt

---

## Windows SmartScreen

El instalador de Windows está firmado digitalmente. Microsoft Defender SmartScreen puede seguir mostrando una advertencia en algunos casos, por ejemplo, si la versión se ha publicado recientemente.

Si Windows muestra una advertencia de SmartScreen al ejecutar el instalador:

1. Haz clic en **Más información (More info)**.
2. Comprueba que el editor sea TIP TEKNOLOGI I PRAKSIS AS.
3. Haz clic en **Ejecutar de todas formas (Run anyway)**.

---

## Ejecutar desde el código fuente

<details>
<summary>Mostrar instrucciones</summary>

Requisitos:

- Python 3.13+

En Ubuntu/Debian, instala las dependencias del sistema necesarias para PyGObject y la bandeja del sistema:

    sudo apt install pkg-config libcairo2-dev libgirepository-2.0-dev gcc python3-dev gir1.2-ayatanaappindicator3-0.1 gir1.2-notify-0.7

Crea un entorno virtual:

    python -m venv .venv

Actívalo en Linux o macOS:

    source .venv/bin/activate

Actívalo en Windows (PowerShell):

    .venv\Scripts\Activate.ps1

Instala las dependencias:

    pip install -r requirements.txt
    pip install -e .

En Linux, instala también las dependencias de la bandeja del sistema:

    pip install -r requirements-linux-desktop.txt

Ejecuta:

    python -m tapmap

Para obtener información sobre pruebas, compilación, empaquetado, firma y flujos de trabajo de publicación, consulta la [guía de compilación](https://olalie.github.io/tapmap/build/).

</details>

---

## Proyecto

[TapMap](https://tip.no/tapmap) está desarrollado por Ola Lie en [TIP Teknologi i Praksis AS](https://tip.no).

---

## Licencia

Licencia MIT

---


## Agradecimientos

Muchas gracias a los miembros de la comunidad que han notificado errores, probado versiones preliminares y sugerido mejoras.

- A @zero77, por informar del fallo de inicio en Debian Forky y probar exhaustivamente las compilaciones de diagnóstico, el comportamiento de la bandeja del sistema y la solución definitiva.
- A @Phil353556, por informar del fallo de inicio en Ubuntu 24.04, probar la solución, probar Docker en Raspberry Pi y sugerir mejoras en los registros y la documentación de Docker.
- A @dylanpulver, por el análisis detallado de la compatibilidad de las compilaciones de Linux y los conflictos entre bibliotecas.

- A @sersora0986, por informar del problema de rendimiento del renderizador de Dash y probar compilaciones de diagnóstico para ayudar a identificar la causa.
- A @faxotherapy, por informar de problemas de compatibilidad con macOS y probar las compilaciones para Intel.
- A @nafarinha, por confirmar la compatibilidad con distintas arquitecturas y validar el comportamiento en macOS.

- A @TechStud, por informar de vulnerabilidades de seguridad en la imagen de Docker y de la ausencia de un canal privado para notificar vulnerabilidades.
- A @totti4ever, por informar de problemas de Docker con múltiples arquitecturas y confirmar la solución en arm64.
- A @khadanja, por sugerir una solución alternativa basada en Docker.

- A @TechnVision, por plantear la necesidad de configurar el puerto.
- A @desrod, por sugerir una solución para permitir la configuración del puerto.
- A @hugalafutro, por sugerir el soporte opcional de SYS_PTRACE para la visibilidad de los procesos en Linux.

- A @mad-tunes, por sugerir un control opcional de la apertura del navegador al ejecutar TapMap como servicio y un periodo configurable de conservación de la caché para reducir la saturación visual del mapa en sistemas con mucha actividad.

- A @forthrin, por sus detallados comentarios sobre la primera experiencia de uso y sus sugerencias, que mejoraron la navegación por el mapa y la facilidad de uso en general, y por informar de que no se abría ninguna pestaña del navegador cuando TapMap ya estaba en ejecución, lo que llevó a registrar los fallos de apertura del navegador.

- A @Zigul1, por informar de los enlaces rotos de MaxMind en GeoIP Database Management.

- A @JustinWebDev, por informar del problema del indicador de carga en las ventanas y por sus comentarios, que permitieron aclarar los ámbitos de vinculación en Open ports y mejorar la claridad de la opción Technical details.
