# Plan del proyecto

> **Lo que este plan no sabe todavía.** Se ha hecho en sala limpia: no se ha abierto el APK ni el código del repositorio de Dino. Todo lo que se dice del original viene de tu descripción. El análisis archivo por archivo queda pendiente (apartado 2).

## 1. Resumen ejecutivo

- Esta app es una implementación propia, escrita desde cero. No contiene código, textos ni imágenes de Dino.
- La base es la que propusiste: Python con FastAPI por dentro y React por fuera. Para la ventana se ha elegido Electron en vez de pywebview.
- Las IA son intercambiables. Pasan todas por la misma interfaz y cada capacidad puede ir a una distinta.
- Se conectan con tu suscripción (OpenCode Go, ChatGPT, Claude, Grok, GitHub Copilot), con una clave (Gemini, OpenAI y compatibles) o dentro de tu ordenador (Ollama).
- Cinco personajes propios en 3D (dino, robot, zorro, panda y pingüina), cada uno con su voz.
- Funciona sin internet: oye con Whisper, habla con voces naturales (Supertonic) en español, inglés y hindi, y conversa con un modelo pequeño a través de llama.cpp.
- Sin ninguna IA conectada, un motor básico atiende las órdenes frecuentes.
- Hay versión para Linux, Windows y Android. En los ordenadores están hechas las fases 1 a 3, salvo lo que se marca como pendiente.
- La versión de Android usa la misma interfaz y el mismo motor que el ordenador, dentro de una app pequeña en Java que aporta la voz, los avisos y los permisos del teléfono.
- Los dos riesgos mayores son la licencia del original, sin confirmar, y el control de pantalla en Android.

## 2. Análisis del repositorio

### Lo que se sabe por tu descripción

| Dato | Consecuencia |
| --- | --- |
| Hay dos carpetas, `mac/` y `windows/`, con cerca del 70 % del código | No hay versión de Linux: todo lo que dependa del sistema hay que hacerlo de nuevo |
| Backend en Python con FastAPI | La idea sirve en Linux tal cual. En Android, no de forma directa |
| Frontend en React | La idea sirve en Linux. En Android solo dentro de una vista web |
| Escritorio con pywebview | En Linux depende de WebKitGTK, menos fiable con cámara y micrófono |
| Modelos locales de texto, voz y oído | Hay equivalentes abiertos para Linux y para Android |

### Qué se podría reutilizar y qué no

Es una previsión por tipo de pieza. No es el resultado de haber leído los archivos.

| Pieza | Linux | Android |
| --- | --- | --- |
| Lógica de notas, tareas y actas | Reutilizable en principio | Reutilizable: aquí funciona el mismo motor |
| Llamadas a Gemini y OpenAI | Reutilizable en principio | Reutilizable en principio |
| Pantallas de React | Reutilizables en principio | Reutilizables, con un diseño para pantallas estrechas |
| Abrir apps, ventanas, avisos | Reescribir (X11 y Wayland) | Reescribir (Accesibilidad) |
| Micrófono, voz y palabra de activación | Adaptar | Reescribir con servicio en primer plano |
| Antivirus | Reescribir (ClamAV) | No es posible igual: Android aísla las apps |
| Instaladores | Reescribir (AppImage, deb) | APK propio |

"Reutilizable" habla de la técnica. Que esté permitido depende de la licencia (apartado 7). Esta versión no reutiliza nada.

### Cómo completar este apartado

1. Activa el modo Deep en los ajustes de Craft Anything y pide el análisis del repositorio, o pega su lista de archivos en el chat de Craft Anything.
2. Hasta entonces no se citan rutas concretas, porque serían inventadas.

## 3. Arquitectura propuesta

```
        LINUX Y WINDOWS                              ANDROID

 +---------------------------+              +------------------------------+
 | Ventana: Electron + React |              | App en Java + vista web      |
 | micro, cámara, avisos     |              | micro, cámara, avisos        |
 +-------------+-------------+              +---------------+--------------+
               | HTTP local con llave                       | HTTP local con llave
 +-------------v-------------+              +---------------v--------------+
 | Backend: Python + FastAPI |              | Backend: el mismo, en Python |
 |                           |              |                              |
 |  Agente  -> Herramientas  | <--mismo---> |  Agente  -> Herramientas     |
 |     |        + permisos   |   código     |     |        + permisos      |
 |  Reparto por capacidad    |              |  Reparto por capacidad       |
 +--+------+------+-------+--+              +--+------+------+--------+----+
    |      |      |       |                    |      |      |        |
 Gemini OpenAI Ollama  Local                Gemini OpenAI  Tu PC    Voz y oído
                      Whisper                             (opcional) del teléfono
                      Supertonic
                      llama.cpp
```

### Ventana de escritorio: Electron

| Opción | A favor | En contra |
| --- | --- | --- |
| **Electron** (elegida) | Cámara, micrófono, captura y atajos globales funcionan igual en todas las distribuciones | Ocupa más |
| Tauri | Muy ligera | En Linux usa WebKitGTK; suma Rust al proyecto |
| pywebview | Todo en Python | En Linux usa WebKitGTK o Qt; bandeja y atajos aparte |

En un asistente de voz, que el micrófono funcione siempre pesa más que el tamaño.

### Android: el mismo motor dentro de la app

| Opción | Veredicto |
| --- | --- |
| **Python dentro del teléfono** (elegida) | Un solo código para los tres sistemas. Los modelos pesados se quedan fuera: la voz y el oído los pone el teléfono (con un oído propio de 103 MB si el suyo no funciona), y las alarmas las guarda Android aunque la app se cierre |
| Kotlin nativo | Obliga a escribir y mantener todo dos veces. Hará falta en parte para el control de pantalla y la palabra de activación |
| Solo una web que use tu PC | Útil como apoyo, pero deja de funcionar si el PC está apagado |

Se comparten la interfaz, los proveedores, las herramientas, las instrucciones al modelo y las pruebas.

## 4. Plan por fases

| Fase | Entregable | Estado |
| --- | --- | --- |
| 1. Base (MVP) | Conversación, capa de proveedores, notas, tareas, recordatorios, motor básico | Hecho |
| 2. Voz y sin internet | Whisper, voces naturales en 3 idiomas, modelo local, palabra de activación | Hecho |
| 3. Funciones Pro en Linux | Reuniones y actas, correo, archivos, cámara y pantalla, ventanas, control del ratón y el teclado, seguridad | Hecho, con los límites del apartado 5 |
| 4a. Instaladores | AppImage y deb para Linux, instalador y zip para Windows | Hecho. El de Windows solo se ha probado en un Windows simulado |
| 4b. Más correo y escritorio | Acceso con OAuth para Microsoft y Google, adjuntos, calendario, control en Wayland | Pendiente |
| 5. Android básico | APK con conversación, proveedores con clave, notas, tareas con alarma, correo, cámara y voz al pulsar | Hecho. Probado en un teléfono virtual |
| 6. Android sin internet | sherpa-onnx para voz y oído, modelo pequeño opcional, palabra de activación | Pendiente |
| 7. Android Pro | Control de pantalla con permiso paso a paso | Pendiente |
| 3b. Encargos largos | Plan a la vista, permisos que no cortan el encargo, reintentos, parar y seguir | Hecho. Probado con Claude y OpenCode Go sin control de pantalla; con pantalla, con una IA simulada |
| 8a. Órdenes a distancia | Dar órdenes al PC desde el teléfono por la red de casa, con conexión cifrada, permisos y vista de la tarea | Hecho. Probado con un teléfono virtual |
| 8c. Encender el PC y permiso general | Despertar el PC por la red, abrir su sesión si la persona lo activó, abrirse al encender y hacerlo todo sin preguntar | Hecho. Probado con una red y un sistema simulados; falta un PC real |
| 8b. Unir los dos | Sincronización cifrada de notas y tareas; órdenes desde fuera de casa | Pendiente |

El orden no es casual: el control de pantalla en Android va casi al final porque es lo más delicado y lo que menos bloquea al resto.

## 5. Funciones Pro como requisitos técnicos

| Función | Linux y Windows | Android | Notas |
| --- | --- | --- | --- |
| Notas | Hecho | Hecho | Búsqueda por palabras y, con Gemini, OpenAI u Ollama, por significado |
| Actas de reunión | Hecho | Hecho, si conectas una IA que escuche | Graba solo tu micrófono, no el sonido del PC. No distingue quién habla. Sin una IA separa frases, no resume |
| Tareas y recordatorios | Hecho | Hecho | En Linux avisan mientras la app está abierta o en segundo plano. En Android, con alarmas exactas |
| Correo de varias cuentas | Hecho por IMAP y SMTP | Hecho | Gmail, Yahoo e iCloud piden contraseña de aplicación. Outlook exige OAuth: pendiente |
| Archivos | Hecho: texto, PDF (leer) y .docx | Hecho, solo en la carpeta propia de la app | Solo carpetas permitidas. Copia previa al editar. En .docx se pierde el formato al guardar |
| Visión por cámara | Hecho con Gemini, OpenAI u Ollama | Hecho | El modelo local incluido no ve. En local hace falta un modelo de visión en Ollama y un equipo potente |
| Ver la pantalla | Hecho | Pendiente | La imagen se envía solo si lo permites |
| Antivirus | Parcial: usa ClamAV si está instalado | No: Android aísla las apps | En Android una app no puede revisar a otras por dentro |
| Fuga de datos | Hecho | Hecho | Contraseñas, correos y claves escritas en archivos. Consultar filtraciones necesita internet |
| Modo sin internet | Hecho | Parcial: órdenes del motor básico, notas y tareas | Unos 2,2 GB con todos los paquetes |
| Voz en español, inglés y hindi | Hecho | Hecho, con las voces del teléfono | El hindi es el idioma con menos órdenes en el motor básico |
| Palabra de activación | Hecho | Pendiente, gasta batería | En Android obliga a mostrar un aviso permanente |
| Control de la pantalla | Hecho en X11: ve la pantalla, mueve el ratón y escribe para completar tareas | Pendiente, necesita Accesibilidad | Necesita una IA que vea imágenes. Pide permiso por tarea y otra vez en los pasos delicados, salvo que la persona dé permiso para todo. Wayland lo impide por diseño |
| Llamadas de voz | Conversación continua con el asistente | Viable | No hace llamadas telefónicas |

### Cómo maneja la pantalla

1. Pides algo dentro de un programa o una web. Asistentec enseña la tarea y espera tu permiso.
2. Se aparta y deja un panel pequeño con lo que está haciendo y el botón Parar.
3. Hace una captura, la IA decide un paso, Asistentec lo da y vuelve a mirar. Como mucho 40 pasos o 15 minutos.
4. Cuando lo ve terminado, te cuenta el resultado.

Hay límites que pone la app, no la IA:

- Sin el panel a la vista no se mueve nada.
- Si mueves el ratón, se detiene y pregunta. Con Ctrl + Alt + P para del todo.
- Vuelve a pedir permiso antes de enviar, comprar, borrar, instalar o escribir en una terminal. Lo detecta por lo que dice la IA y por el texto de los botones, así que puede escaparse alguno raro: conviene mirar mientras trabaja.
- No escribe contraseñas ni datos de tarjeta: te pide que lo hagas tú.
- No puede pulsar en sus propias ventanas, así que no puede darse permiso.

Las capturas se envían a la IA elegida para ver imágenes y no se guardan en el disco. Con una web o un correo malintencionado, el texto que aparezca podría intentar darle órdenes. Se le indica que no las siga, pero ningún modelo es infalible.

## 6. Capa de proveedores de IA

Cada proveedor declara qué sabe hacer. El resto de la app pide una capacidad y no sabe quién la atiende.

```python
class Provider(ABC):
    capabilities = ()          # chat, vision, transcribe, tts, embed

    @property
    def is_local(self) -> bool: ...   # ¿los datos se quedan aquí?

    async def models(self) -> list[str]: ...
    async def chat(self, messages, tools, model): ...      # entrega texto y llamadas a herramientas
    async def transcribe(self, wav, language, model): ...
    async def speak(self, text, language, model): ...
    async def embed(self, texts, model): ...
```

La visión no es un método aparte: es una conversación cuyos mensajes llevan imágenes. La capacidad `vision` indica quién las admite.

### Añadir un proveedor nuevo

**Si habla el formato de OpenAI**, no hay que programar: se añade desde la pantalla Proveedores de IA con su dirección y su clave.

**Si tiene un formato propio**, basta un archivo en `backend/providers/`. Se detecta solo al arrancar.

```python
@register("mi_ia")
class MiIA(Provider):
    title = "Mi IA"
    capabilities = (CHAT,)
    defaults = {CHAT: "modelo-1"}

    async def chat(self, messages, tools, model):
        pregunta = messages[-1].text
        r = await request(self.label, "POST", "https://api.ejemplo.com/chat",
                          headers={"Authorization": f"Bearer {self.key}"},
                          json={"model": model, "prompt": pregunta})
        yield r.json()["answer"]
```

### Usar tu suscripción en vez de una clave

Hay dos formas:

- **Dentro de la app** (Linux, Windows y Android): ChatGPT y OpenCode Go dejan que otras apps abran su página de inicio de sesión en el navegador. Asistentec nunca ve tu contraseña; guarda el permiso que le dan en el llavero del sistema o en el espacio privado de la app, y lo devuelve al desconectar.
- **Con su programa oficial** (Linux y Windows): Asistentec lanza ese programa, le pasa la conversación y lee la respuesta. No lee ni guarda tu contraseña ni tu sesión.

| Plataforma | Cómo se entra | Ve imágenes | Comprobado |
| --- | --- | --- | --- |
| OpenCode Go | En el navegador, o con `opencode` | Según el modelo | Con una plataforma simulada; una cuenta Go real, no |
| ChatGPT | En el navegador, o con `codex` u `opencode` | Sí | Con una plataforma simulada; una cuenta real, no |
| Claude | `claude` | Sí | Con una cuenta real |
| Grok | `grok` | No | Con una cuenta real |
| GitHub Copilot | `opencode`, que la app descarga | Según el modelo | Sin probar con una cuenta |
| Gemini | Ninguno | | Google no permite este uso: hace falta una clave |

- **Esos programas no actúan por su cuenta.** Se les quitan sus herramientas de fábrica, trabajan en una carpeta vacía y, si anuncian o usan alguna, Asistentec corta la respuesta.
- **Las acciones siguen siendo de Asistentec**, con las mismas aprobaciones que con cualquier otra IA.
- **Solo conversan y ven imágenes.** Oír y hablar sigue a cargo de los paquetes locales o de una IA con clave.
- **Gastan de tu plan.** Si llegas a su límite, Asistentec lo dice y puedes cambiar de IA.
- **OpenCode y Grok guardan la conversación** en su propio historial de tu ordenador. Con Claude y ChatGPT se pide que no se guarde.

### Reglas que evitan el acoplamiento

- **Reparto por capacidad.** Se puede hablar con Gemini, escuchar con Whisper local y responder con una voz local.
- **Modo sin internet en un solo sitio.** El reparto descarta cualquier proveedor que no sea local.
- **Mismas pruebas para todos.** Las pruebas ejecutan el mismo recorrido contra OpenAI, Gemini y Ollama simulados.
- **Las herramientas son de la app**, no del proveedor, y las delicadas esperan siempre tu aprobación.

## 7. Riesgos y licencias

Esto es orientación, no asesoramiento legal.

### El proyecto original

- **Licencia sin confirmar.** Que un repositorio sea público no da permiso para copiarlo. Si no hay archivo `LICENSE`, se aplica "todos los derechos reservados".
- **Ideas sí, expresión no.** Puedes hacer una app con las mismas funciones. No puedes copiar código, textos, iconos ni voces sin permiso.
- **Nombre.** "Dino" identifica al producto de otra persona. Por eso esta app se llama Asistentec, y puedes cambiarlo en Ajustes.
- **Si quieres usar parte de su código**, pide permiso por escrito al autor o cumple su licencia.

### Las piezas usadas aquí

| Pieza | Licencia | Atención |
| --- | --- | --- |
| Electron, React, FastAPI | MIT | Conservar los avisos |
| Whisper y faster-whisper, llama.cpp | MIT | Conservar los avisos |
| Qwen2.5 1.5B | Apache 2.0 | Otros tamaños de Qwen tienen otra licencia |
| Three.js | MIT | Dibuja los personajes, que son diseños propios |
| Supertonic 3 (voces naturales) | Programa MIT; modelo OpenRAIL-M | Permite uso comercial, con usos prohibidos como engañar o suplantar a alguien |
| Piper (`piper-tts`) | GPL 3 | No va en los instaladores: distribuirla obligaría a publicar el código de lo que se combine con ella. Solo se usa si la instalas en tu copia |
| Voces de Piper | Una por voz | Revisa la ficha de cada voz antes de un uso comercial |
| ClamAV | GPL 2 | Se usa como programa aparte, no se incluye |

### Las suscripciones

- **Son para uso personal.** Anthropic permite que uses su programa con tu propia cuenta, pero no que una app ofrezca a otras personas entrar con la suya. Por eso las versiones para compartir no ofrecen Claude por suscripción; con clave sí funciona.
- **ChatGPT ofrece este inicio de sesión a proyectos de código abierto.** El código es público, pero falta elegir una licencia abierta para cumplirlo del todo.
- **OpenCode Go está pensado para programar.** Vigila los usos que se salen de lo normal. Un asistente personal hace pocas peticiones, pero su permiso para este uso no está confirmado.
- **Google considera una infracción** usar su suscripción de Gemini desde programas de terceros. Por eso no se ofrece.
- **Las condiciones cambian.** Revísalas de vez en cuando en la web de cada plataforma.

### Permisos peligrosos en Android

- **Accesibilidad** permite leer todo lo que hay en pantalla y pulsar por ti: contraseñas, bancos y mensajes incluidos. Es el mismo permiso que buscan los programas maliciosos.
- **Play Protect** puede bloquear la instalación y Google Play restringe mucho ese uso. Lo realista es un APK propio.
- **No desactives Play Protect** para todo el teléfono. Si hace falta, autoriza solo esta app.
- **Medidas previstas:** desactivado de fábrica, lista de apps permitidas, bancos y contraseñas excluidos, aprobación antes de cada acción y un botón de parada visible.

### Riesgos técnicos

| Riesgo | Qué se hace |
| --- | --- |
| Un correo o un archivo contiene órdenes para engañar a la IA | Se trata como datos; enviar, escribir, cerrar o abrir páginas exige aprobación |
| El modelo local se equivoca | Las órdenes claras las resuelve el motor básico |
| Grabar a otras personas | La app recuerda avisar; el audio no se guarda |
| Claves robadas | Van al llavero del sistema y no se reenvían si cambia la dirección del proveedor |
| Cambian los modelos de Gemini u OpenAI | La lista se consulta al proveedor y el modelo se elige en pantalla |

### Las voces de Dino

No se han copiado: no se sabe qué voces usa, y si son suyas o de un servicio de pago no se pueden sacar de su app. Si averiguas que son las de Gemini u OpenAI, conecta ese servicio con tu clave y elige la misma voz en Ajustes.

## 8. Próximos pasos

1. **Prueba la voz.** En Proveedores de IA descarga "Oído" y "Voces naturales", y di "Asistentec, recuérdame…".
2. **Conecta una IA.** Con tu suscripción en la pantalla IA, con una clave, o con Ollama si prefieres no enviar nada fuera.
3. **Mira la licencia** en la portada del repositorio original.
4. **Decide si quieres el análisis del repositorio.** Para descargarlo aparte, sin mezclarlo con este proyecto:

```
mkdir -p ~/referencias
git clone https://github.com/omarzamurai/dino.git ~/referencias/dino
ls ~/referencias/dino ~/referencias/dino/mac ~/referencias/dino/windows
```

5. **Qué mirar primero en él**, por este orden: licencia, instrucciones de instalación, lista de dependencias de Python, archivo que arranca FastAPI, llamadas a Gemini y OpenAI, y diferencias entre `mac/` y `windows/`. Esas diferencias señalan lo que habría que hacer para Linux.

### Estructura de este proyecto

```
app/
  backend/            Python + FastAPI
    providers/        una IA por archivo; aquí se añaden las nuevas
    services/         notas, correo, archivos, escritorio, seguridad, modelos locales
    agent.py          conversación con herramientas
    tools.py          acciones y aprobaciones
    basic.py          órdenes sin IA
  electron/           ventana, avisos y permisos
  src/                pantallas en React
  tests/              pruebas del backend
  docs/PLAN.md        este documento
  android/            app de Android
  packaging/          iconos de los instaladores
```
