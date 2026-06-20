"""Carga los documentos legales (Términos, Privacidad, Descargo) v1.0.

Contenido editable luego desde el admin de Django. Reejecutar refresca el texto.
Uso: python manage.py seed_terms
"""
from django.core.management.base import BaseCommand

from apps.accounts.models import TermsDocument

TOS = """# Términos de Servicio

_Última actualización: junio de 2026 · Versión 1.0_

## 1. Servicio en fase de prueba
asistente·legal está en fase de prueba (beta). Las funcionalidades pueden cambiar, interrumpirse o descontinuarse sin previo aviso, y pueden existir errores. Al usar el servicio aceptas que es una versión en desarrollo.

## 2. Naturaleza del servicio
asistente·legal es un asistente de orientación basado en inteligencia artificial sobre causas del Poder Judicial de Chile. Este servicio:

- Entrega información general y orientativa sobre tus causas.
- Accede a información disponible en el portal del Poder Judicial.
- **No constituye asesoría legal** formal ni profesional, ni crea relación abogado–cliente.
- No reemplaza la consulta con un abogado habilitado.

## 3. Elegibilidad y cuentas
- El servicio es para **litigantes y usuarios legítimos** con interés en las causas que consultan (la propia persona, su abogado o el estudio a cargo).
- Debes registrarte con un **correo real y verificable** y mantener la confidencialidad de tus credenciales.
- Eres responsable de la actividad realizada desde tu cuenta.

## 4. Uso aceptable
Te comprometes a:

- Usar la plataforma de buena fe y con fines lícitos.
- No vulnerar la seguridad ni sobrecargar el sistema ni el portal del Poder Judicial.
- No consultar masivamente causas de terceros sin interés legítimo, ni revender o redistribuir los datos.
- No usar la información para fines ilegales.

## 5. Créditos y pagos
- El servicio funciona con **créditos prepagados** por organización. Responder en el chat, actualizar una causa o el análisis con IA descuentan crédito.
- Durante la fase de prueba se otorga un **crédito de bienvenida** y los valores pueden ajustarse.
- Las recargas con tarjeta se habilitarán más adelante.

## 6. Disponibilidad
El servicio depende de fuentes externas (Poder Judicial) y puede tener interrupciones, límites de uso y cambios de funcionalidad sin previo aviso.

## 7. Modificaciones
Podemos modificar estos términos. Cuando cambie la versión, se te pedirá **aceptarlos nuevamente**. El uso continuado implica aceptación.

## 8. Aceptación
Al crear una cuenta confirmas que leíste, entendiste y aceptas estos Términos, la Política de Privacidad y el Descargo de responsabilidad.
"""

PRIVACY = """# Política de Privacidad

_Última actualización: junio de 2026 · Versión 1.0_

Tratamos tus datos conforme a la normativa chilena de protección de datos personales (Ley 19.628 y su actualización, Ley 21.719).

## 1. Información que recopilamos
- **Datos de cuenta:** nombre, correo electrónico y teléfono (opcional).
- **Datos de causas:** la información de las causas que registras y la obtenida del portal del Poder Judicial.
- **Historial de consultas:** preguntas y respuestas del asistente.
- **Datos de uso y facturación:** consumo de créditos y actividad en la plataforma.

## 2. Residencia y procesamiento de los datos
- El **corpus de tus causas y sus índices se procesan y almacenan on-premise en Chile**; no se envían completos a la nube.
- Para responder tus consultas, solo los **fragmentos mínimos** recuperados se envían al proveedor de IA (OpenAI / Anthropic). Los **embeddings se generan localmente**.

## 3. Uso de la información
Usamos tu información para prestar el servicio, gestionar tu cuenta y autenticación, facturar el consumo de créditos, enviarte comunicaciones del servicio (verificación, notificaciones de tus causas) y mantener la seguridad.

## 4. No compartimos tu información
No vendemos ni arrendamos tus datos personales. Solo los compartimos cuando lo exija la ley o una autoridad competente, o con los proveedores estrictamente necesarios para operar (IA, correo), bajo el mínimo necesario.

## 5. Seguridad
Aplicamos medidas razonables: contraseñas cifradas, HTTPS, acceso restringido, verificación por correo y base de datos privada. Ningún sistema es 100% seguro; al usar una versión en prueba reconoces los riesgos inherentes.

## 6. Tus derechos (ARCO)
Tienes derecho a **acceder, rectificar, cancelar (eliminar) y oponerte** al tratamiento de tus datos, y a **retirar tu consentimiento** en cualquier momento. Para ejercerlos, contáctanos.

## 7. Conservación y eliminación
Conservamos tus datos mientras tu cuenta esté activa o según sea necesario para el servicio. Puedes solicitar la eliminación de tu cuenta y datos asociados.

## 8. Cookies
Usamos solo cookies de sesión esenciales (autenticación, preferencias como el tema). No usamos cookies de publicidad ni rastreo de terceros.

## 9. Cambios
Esta política puede actualizarse. Los cambios relevantes se notificarán en el sitio y, si corresponde, se pedirá nueva aceptación.

## 10. Contacto
Para consultas de privacidad o ejercer tus derechos, escríbenos a nuestro correo de contacto.
"""

DISCLAIMER = """# Descargo de responsabilidad

> **Importante:** asistente·legal es una herramienta de apoyo en fase de prueba. No la uses como única fuente para decisiones legales.

## 1. No constituye asesoría legal
La información del sistema:

- **No** constituye asesoría legal profesional.
- **No** reemplaza la consulta con un abogado habilitado en Chile.
- **No** crea relación abogado–cliente.
- **No** debe ser la base única para tomar decisiones legales.

## 2. La IA es un apoyo
Las respuestas son generadas por inteligencia artificial y **pueden contener errores** o estar desactualizadas. Por eso el asistente **cita la fuente** (trámite, folio, fecha) cuando usa documentos, para que puedas contrastar.

## 3. Verificación obligatoria
Toda información debe ser **verificada** con las fuentes oficiales del Poder Judicial y, para decisiones importantes, **con un abogado habilitado**. Los datos del portal pueden estar incompletos o desactualizados.

## 4. Responsabilidad del usuario
Eres el único responsable de las decisiones que tomes, de verificar la información antes de actuar, y del **cumplimiento de plazos y requisitos procesales**.

## 5. Limitación de responsabilidad
Los operadores de asistente·legal **no asumen responsabilidad** por errores u omisiones en la información, pérdidas o daños derivados del uso del servicio, interrupciones o fallos técnicos, ni por **plazos procesales perdidos** o actuaciones basadas en la información del sistema.

## 6. Fase de prueba
El servicio está en desarrollo activo: las funcionalidades pueden cambiar, pueden existir errores y el servicio puede interrumpirse.

> **Recomendación:** consulta siempre con un abogado habilitado para tu situación particular. Esta plataforma es solo una herramienta de apoyo informativo.
"""

DOCS = {
    TermsDocument.DocType.TOS: ("Términos de Servicio", TOS),
    TermsDocument.DocType.PRIVACY: ("Política de Privacidad", PRIVACY),
    TermsDocument.DocType.DISCLAIMER: ("Descargo de responsabilidad", DISCLAIMER),
}


class Command(BaseCommand):
    help = "Carga/actualiza los documentos legales (v1.0)."

    def handle(self, *args, **options):
        for doc_type, (title, body) in DOCS.items():
            obj, created = TermsDocument.objects.update_or_create(
                doc_type=doc_type, version="1.0",
                defaults={"title": title, "body": body, "is_current": True})
            self.stdout.write(f"{'creado' if created else 'actualizado'}: {title}")
        self.stdout.write(self.style.SUCCESS("Documentos legales cargados."))
