<div align="center">
  <h1>PipoLauncher - Informacion general</h1>
  <img src="resources/head.png" alt="PipoLauncher">
</div>

<br>

PipoLauncher es un proyecto independiente creado con fines educativos y de utilidad personal. Este software no está afiliado, respaldado, asociado ni patrocinado por Mojang AB, Microsoft Corporation ni ninguna de sus filiales. 'Minecraft' es una marca comercial de Mojang Synergies AB. Se recomienda a todos los usuarios adquirir una copia oficial del juego para apoyar a los desarrolladores.

- Este proyecto fue desarrollado en su mayoría utilizando Inteligencia Artificial. Su único propósito es facilitar la comprensión del lenguaje de programación Python y el uso de sus diferentes librerías en un entorno práctico, como lo es la creación de un Launcher.

SISTEMA OPERATIVO  -  (verificado)
----------------------------------
■	Windows 10 u 11, 64 bits.   OBLIGATORIO

Motivo: el launcher usa funciones propias de Windows (lectura de la memoria del equipo, cifrado DPAPI de credenciales, registro de Windows, lanzamiento de procesos) y descarga los componentes de Java y las librerías nativas para "windows-x64" / arquitectura Windows correspondiente. Las versiones recientes de Minecraft usan Java 21 o 25, que también piden Windows 10 o superior.

Aun no se ha probado el launcher en: macOS, Linux, Windows de 32 bits ni Windows en equipos ARM.

CUENTAS Y MODOS DE JUEGO  -  (verificado)
-----------------------------------------
■	Cuenta Microsoft (OAuth Device Code): permite iniciar sesión con cuenta oficial mediante código en microsoft.com/link (Xbox Live -> XSTS -> Minecraft), mostrando gamertag y avatar (de Xbox o de la skin) y cifrando el refresh token en disco con DPAPI de Windows.

■	Modo offline: permite jugar ingresando un nombre de usuario local y genera un UUID offline determinista (OfflinePlayer:<nick>). Los servidores con verificación de cuenta oficial no aceptan este modo.

PERFILES DE JUEGO  -  (verificado)
-----------------------------------
■	Cada perfil tiene su propia carpeta de juego en %APPDATA%\.minecraft\Pipolauncher\profiles\<id>\game\ (mods, mundos/saves, resourcepacks, opciones y configuraciones separadas), compartiendo en .minecraft los archivos pesados (versions, libraries, assets, runtime y natives).

■	Se pueden crear, editar (nombre, versión con filtros por tipo o mods, y parámetros extra de JVM o juego), eliminar y abrir su carpeta desde el launcher.

■	Al crear un perfil, se importan automáticamente datos base (options.txt, optionsof.txt, servers.dat, resourcepacks) si existen y no superan el límite de tamaño, y se consulta si se desean copiar los mundos de .minecraft\saves (excepto en versiones anteriores a 1.6, que usan .minecraft directamente).

HARDWARE PARA JUGAR  -  (fuente: Mojang, página actualizada el 21/07/2026)
------------------------------------------------------------------------
El launcher en sí consume muy poco. Lo que pesa es Minecraft, y sus requisitos dependen de la versión que elijas.

VERSIONES ACTUALES de Minecraft: Java Edition (mínimos publicados por Mojang, para 1080p a 30 FPS con el preset "Fast"):

■	Sistema de 64 bits

■	RAM: 8 GB con tarjeta gráfica dedicada, o 12 GB si usás gráficos integrados

■	Procesador de 4 núcleos

■	GPU compatible con Vulkan 1.3 y al menos 2 GB de VRAM

Recomendado por Mojang (1080p a 60 FPS con el preset "Fancy"):

■	  16 GB de RAM

■	GPU más potente, con 6 GB de VRAM

■	Un procesador moderno y más fuerte

Mojang avisa que el juego está pasando de OpenGL a Vulkan, y que en hardware por debajo de esos mínimos el rendimiento no está garantizado y en el futuro podría no iniciar.

VERSIONES ANTERIORES: piden bastante menos. Con 4 GB
de RAM, un procesador de 2 núcleos o más y una GPU integrada reciente con los controladores al día, suelen andar. Las más viejas (1.8, 1.12, etc.) funcionan incluso en equipos más modestos.

MEMORIA RAM QUE PUEDE ASIGNAR EL LAUNCHER  -  (verificado)
----------------------------------------------------------
Al juego se le puede dar toda la RAM del equipo MENOS una reserva para Windows: lo mayor entre 2 GB y el 25 % del total.

       RAM del equipo  ->  Máximo asignable
             4 GB      ->        2 GB
             8 GB      ->        6 GB
            16 GB      ->       12 GB
            32 GB      ->       24 GB

Esto se puede cambiar en el engranaje, arriba a la derecha.

ESPACIO EN DISCO  -  (orientativo)
----------------------------------
Todo se guarda en:  %APPDATA%\.minecraft (la configuración, cuentas, perfiles y logs, en la subcarpeta Pipolauncher)

■	Launcher, configuración, perfiles y logs: unos pocos MB (más lo que ocupen los mods o mundos guardados en cada perfil).

■	Java: runtimes oficiales de Mojang (8, 16, 17, 21, 25) y, si hace falta para instaladores de mods en el sistema, Eclipse Temurin en Pipolauncher\java. Según lo instalado, puede sumar alrededor de 1 GB o más.

■	Cada versión de Minecraft: el juego (~20-30 MB) más sus librerías. Los recursos (sonidos, idiomas, texturas) se comparten entre versiones y pueden llegar a varios cientos de MB.

  Recomendado: al menos 5 GB libres para empezar y 10 GB o más si
  vas a instalar muchas versiones o perfiles con mods. Un SSD acelera mucho la carga.

CONEXIÓN A INTERNET  -  (verificado)
------------------------------------
■	Hace falta para el primer inicio, para iniciar sesión con cuenta Microsoft, para buscar/descargar actualizaciones del launcher y para descargar versiones marcadas con [+].

■	Para jugar versiones ya instaladas en modo offline NO hace falta: el launcher usa la última lista de versiones guardada.

■	Se recomienda una conexión de 10 Mbps o más para las descargas.

■	Si un firewall, proxy o antivirus bloquea las descargas o funciones del launcher, hay que permitir el acceso HTTPS (puerto 443) a estos dominios:

         		piston-meta.mojang.com
         		launchermeta.mojang.com
         		resources.download.minecraft.net
         		piston-data.mojang.com
         		libraries.minecraft.net
         		api.github.com
         		api.adoptium.net
         		login.microsoftonline.com
         		user.auth.xboxlive.com
         		xsts.auth.xboxlive.com
         		api.minecraftservices.com

Para abrir el enlace del logo, el botón de información o la página de inicio de sesión se necesita un navegador instalado y configurado como predeterminado en Windows.

OTROS DETALLES
--------------
■	No necesita permisos de administrador (escribe solo en su carpeta de usuario y, si instala Java local, configura variables/asociaciones a nivel de usuario).

■	Pantalla: la ventana principal mide 960 x 540. Cualquier resolución desde 1024 x 768 sirve. Con el escalado de Windows alto (150 % o más), la ventana se verá proporcionalmente más grande.

■	Actualizaciones y logs: al abrir, el launcher revisa nuevas releases en GitHub (con opción de autoactualizar el .exe o abrir la descarga). Los logs se guardan en %APPDATA%\.minecraft\Pipolauncher\logs (latest.log, logs rotados e instalador.log) ocultando tokens.

■	Soporte de mods: resuelve cadenas de herencia (inheritsFrom) para versiones como Forge, Fabric, NeoForge u OptiFine y crea/repara launcher_profiles.json cuando es necesario.

■	Si el antivirus marca el .exe, suele ser un falso positivo común en programas empaquetados; hay que agregarlo como excepción.




Fuente de los requisitos de hardware de Minecraft:

https://minecraft.net/en-us/article/minecraft-java-edition-system-requirements
