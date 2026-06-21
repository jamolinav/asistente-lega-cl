"""Causa (agregado central) + entidades PJUD + entidad canónica para cross-causa.

Cambios respecto a la v1: PK surrogate (no el RIT como string-PK), `organization`
en todo el dominio (aislamiento por tenant), y `ParteCanonica` para resolver
litigantes por RUT entre causas (coincidencias / patrones).
"""
from django.conf import settings
from django.db import models


class ParteCanonica(models.Model):
    """Persona/entidad canónica por RUT dentro de una organización (cross-causa)."""

    organization = models.ForeignKey("accounts.Organization", on_delete=models.CASCADE, related_name="partes")
    rut = models.CharField(max_length=15)
    nombre_normalizado = models.CharField(max_length=200, blank=True)
    persona = models.CharField(max_length=15, blank=True, help_text="natural / juridica")

    class Meta:
        unique_together = [("organization", "rut")]
        indexes = [models.Index(fields=["organization", "rut"])]
        verbose_name = "parte canónica"
        verbose_name_plural = "partes canónicas"

    def __str__(self) -> str:
        return self.nombre_normalizado or self.rut


class Causa(models.Model):
    class Status(models.TextChoices):
        NEW = "new", "Nueva"
        PENDING = "pending", "Pendiente"
        PROCESSING = "processing", "Procesando"
        READY = "ready", "Lista"
        ERROR = "error", "Error"
        NO_INFO = "no_info", "Sin info en PJUD"

    # Causa GLOBAL (un registro por RIT, compartido entre seguidores). `organization`
    # queda como ORG CREADORA/DUEÑA (informativo); el acceso real es vía `usuarios`.
    organization = models.ForeignKey("accounts.Organization", on_delete=models.CASCADE, related_name="causas",
                                     help_text="Org que creó el registro (informativo). El acceso es por `usuarios`.")
    competencia = models.ForeignKey("catalog.Competencia", on_delete=models.PROTECT)
    corte = models.ForeignKey("catalog.Corte", on_delete=models.PROTECT)
    tribunal = models.ForeignKey("catalog.Tribunal", on_delete=models.PROTECT)
    libro_tipo = models.ForeignKey("catalog.LibroTipo", on_delete=models.PROTECT)
    rol = models.PositiveIntegerField()
    anio = models.PositiveIntegerField()
    rit = models.CharField(max_length=60, blank=True, help_text="Display: <Libro>-<ROL>-<AÑO>, ej C-13703-2025")

    usuarios = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="causas", blank=True)

    # Metadata PJUD
    caratulado = models.CharField(max_length=255, blank=True)
    est_adm = models.CharField(max_length=60, blank=True)
    proc = models.CharField(max_length=120, blank=True)
    ubicacion = models.CharField(max_length=120, blank=True)
    etapa = models.CharField(max_length=120, blank=True)
    estado_proc = models.CharField(max_length=60, blank=True)
    fecha_ingreso = models.DateField(null=True, blank=True)

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NEW)
    pdf_dir = models.CharField(max_length=2000, blank=True)
    last_scraped_at = models.DateTimeField(null=True, blank=True)
    last_updated_at = models.DateTimeField(null=True, blank=True)

    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="causas_created")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            # GLOBAL: una sola causa por RIT (sin organización). Los usuarios la siguen.
            models.UniqueConstraint(
                fields=["competencia", "corte", "tribunal", "libro_tipo", "rol", "anio"],
                name="uniq_causa_global",
            )
        ]
        indexes = [
            models.Index(fields=["rit"]),
            models.Index(fields=["status"]),
        ]
        verbose_name = "causa"
        verbose_name_plural = "causas"

    def save(self, *args, **kwargs):
        if not self.rit and self.libro_tipo_id:
            self.rit = f"{self.libro_tipo.nombre}-{self.rol}-{self.anio}"
        super().save(*args, **kwargs)

    @property
    def display_title(self) -> str:
        """Identificador para mostrar: la carátula (cómo el abogado reconoce la causa);
        el RIT queda como dato secundario."""
        return self.caratulado or self.rit

    def __str__(self) -> str:
        return self.rit or f"causa #{self.pk}"


class Cuaderno(models.Model):
    causa = models.ForeignKey(Causa, on_delete=models.CASCADE, related_name="cuadernos")
    nombre = models.CharField(max_length=150)
    pjud_value = models.CharField(max_length=60, blank=True)

    class Meta:
        unique_together = [("causa", "nombre")]
        verbose_name = "cuaderno"
        verbose_name_plural = "cuadernos"

    def __str__(self) -> str:
        return f"{self.nombre} (causa {self.causa_id})"


class Historia(models.Model):
    """Trámite del historial de un cuaderno."""

    cuaderno = models.ForeignKey(Cuaderno, on_delete=models.CASCADE, related_name="historias")
    folio = models.CharField(max_length=20, blank=True)
    etapa = models.CharField(max_length=120, blank=True)
    tramite = models.CharField(max_length=120, blank=True)
    desc_tramite = models.CharField(max_length=200, blank=True)
    fec_tramite = models.CharField(max_length=60, blank=True, help_text="Fecha tal como viene de PJUD")
    foja = models.PositiveSmallIntegerField(null=True, blank=True)
    docs = models.JSONField(default=list, blank=True, help_text="URLs de los PDF del trámite")

    class Meta:
        ordering = ["-id"]
        indexes = [models.Index(fields=["cuaderno"])]
        verbose_name = "historia (trámite)"
        verbose_name_plural = "historias (trámites)"

    def __str__(self) -> str:
        return f"Folio {self.folio} — {self.tramite}"


class Litigante(models.Model):
    causa = models.ForeignKey(Causa, on_delete=models.CASCADE, related_name="litigantes")
    parte_canonica = models.ForeignKey(ParteCanonica, on_delete=models.SET_NULL, null=True, blank=True, related_name="litigantes")
    participante = models.CharField(max_length=30, blank=True, help_text="demandante / demandado…")
    rut = models.CharField(max_length=15, blank=True)
    persona = models.CharField(max_length=15, blank=True)
    nombre_razon_social = models.CharField(max_length=200, blank=True)

    class Meta:
        indexes = [models.Index(fields=["causa"]), models.Index(fields=["rut"])]
        verbose_name = "litigante"
        verbose_name_plural = "litigantes"

    def __str__(self) -> str:
        return f"{self.nombre_razon_social} ({self.participante})"


class Notificacion(models.Model):
    causa = models.ForeignKey(Causa, on_delete=models.CASCADE, related_name="notificaciones")
    rol = models.CharField(max_length=30, blank=True)
    estado_notif = models.CharField(max_length=50, blank=True)
    tipo_notif = models.CharField(max_length=50, blank=True)
    fecha_tramite = models.DateField(null=True, blank=True)
    tipo_part = models.CharField(max_length=50, blank=True)
    nombre = models.CharField(max_length=200, blank=True)
    tramite = models.CharField(max_length=120, blank=True)
    obs_fallida = models.TextField(blank=True)

    class Meta:
        indexes = [models.Index(fields=["causa"]), models.Index(fields=["fecha_tramite"])]
        verbose_name = "notificación"
        verbose_name_plural = "notificaciones"


class EscritoPorResolver(models.Model):
    causa = models.ForeignKey(Causa, on_delete=models.CASCADE, related_name="escritos_por_resolver")
    tipo_escrito = models.CharField(max_length=120, blank=True)
    solicitante = models.CharField(max_length=200, blank=True)
    fecha_ingreso = models.DateField(null=True, blank=True)
    doc = models.CharField(max_length=2000, blank=True)

    class Meta:
        indexes = [models.Index(fields=["causa"])]
        verbose_name = "escrito por resolver"
        verbose_name_plural = "escritos por resolver"


class Exhorto(models.Model):
    causa = models.ForeignKey(Causa, on_delete=models.CASCADE, related_name="exhortos")
    rol_origen = models.CharField(max_length=30, blank=True)
    tipo_exhorto = models.CharField(max_length=120, blank=True)
    rol_destino = models.CharField(max_length=30, blank=True)
    tribunal_destino = models.CharField(max_length=200, blank=True)
    estado_exhorto = models.CharField(max_length=50, blank=True)
    fecha_ordena = models.DateField(null=True, blank=True)
    fecha_ingresa = models.DateField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["causa"])]
        verbose_name = "exhorto"
        verbose_name_plural = "exhortos"


class Anexo(models.Model):
    causa = models.ForeignKey(Causa, on_delete=models.CASCADE, related_name="anexos")
    doc = models.CharField(max_length=2000, blank=True)
    fecha = models.DateField(null=True, blank=True)
    referencia = models.CharField(max_length=255, blank=True)

    class Meta:
        indexes = [models.Index(fields=["causa"])]
        verbose_name = "anexo"
        verbose_name_plural = "anexos"


class InformacionReceptor(models.Model):
    causa = models.ForeignKey(Causa, on_delete=models.CASCADE, related_name="informacion_receptores")
    cuaderno = models.ForeignKey(Cuaderno, on_delete=models.SET_NULL, null=True, blank=True, related_name="informacion_receptores")
    datos_retiro = models.TextField(blank=True)
    fecha_retiro = models.DateField(null=True, blank=True)
    estado = models.CharField(max_length=50, blank=True)

    class Meta:
        indexes = [models.Index(fields=["causa"])]
        verbose_name = "información de receptor"
        verbose_name_plural = "información de receptores"


class FechaRelevante(models.Model):
    """Fecha detectada en los documentos (audiencia, comparendo, remate…), con el RECORTE
    de la línea exacta del PDF (la 'foto' del dato) — sirve incluso si venía en una imagen
    escaneada o manuscrita, gracias al OCR."""

    causa = models.ForeignKey(Causa, on_delete=models.CASCADE, related_name="fechas_relevantes")
    tipo = models.CharField(max_length=40, help_text="audiencia, comparendo, remate…")
    fecha = models.DateField(null=True, blank=True)
    fecha_texto = models.CharField(max_length=60, blank=True, help_text="La fecha tal como aparece")
    contexto = models.TextField(blank=True)
    source_path = models.CharField(max_length=2000, blank=True)
    page = models.PositiveSmallIntegerField(default=0)
    snippet_path = models.CharField(max_length=2000, blank=True, help_text="PNG recortado del dato")
    via_ocr = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["fecha", "id"]
        indexes = [models.Index(fields=["causa", "fecha"]), models.Index(fields=["causa", "tipo"])]
        verbose_name = "fecha relevante"
        verbose_name_plural = "fechas relevantes"

    def __str__(self) -> str:
        return f"{self.tipo} {self.fecha_texto} (causa {self.causa_id})"


class FechaSnippetImage(models.Model):
    """PNG del recorte de una FechaRelevante guardado EN LA BD (VPS, compartida).

    El recorte original lo genera el worker on-premise en disco (`snippet_path`); esto persiste
    sus bytes en la base para que el **App Service** (que no tiene ese disco) pueda servir la
    imagen en el chat. Se reemplaza junto con su FechaRelevante (cascade)."""

    fecha = models.OneToOneField(FechaRelevante, on_delete=models.CASCADE, related_name="snippet_image")
    png = models.BinaryField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "imagen de recorte"
        verbose_name_plural = "imágenes de recorte"

    def __str__(self) -> str:
        return f"snippet de fecha {self.fecha_id}"


class AgendaConfig(models.Model):
    """Preferencias de agenda de un usuario (opt-in). Cobro solo al enviar avisos."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="agenda_config")
    enabled = models.BooleanField(default=False, help_text="El usuario activa su agenda")
    notificar_email = models.BooleanField(default=True)
    dias_aviso = models.JSONField(default=list, blank=True, help_text="Días de anticipación, ej [5, 1]")
    # Modelo de EXCLUSIÓN (lista negra): por defecto se incluyen TODOS los tipos, incluso los
    # nuevos que aparezcan a futuro. El usuario solo marca los que NO quiere recibir. Así nunca
    # se pierde un tipo importante por no haberlo seleccionado a tiempo.
    tipos_excluidos = models.JSONField(default=list, blank=True, help_text="Tipos que el usuario NO quiere; el resto (y los nuevos) se incluyen")
    updated_at = models.DateTimeField(auto_now=True)

    DIAS_AVISO_DEFAULT = [5, 1]

    class Meta:
        verbose_name = "configuración de agenda"
        verbose_name_plural = "configuraciones de agenda"

    def dias(self):
        return sorted({int(d) for d in (self.dias_aviso or self.DIAS_AVISO_DEFAULT) if int(d) >= 0}, reverse=True)

    def incluye_tipo(self, tipo: str) -> bool:
        return tipo not in (self.tipos_excluidos or [])


class EventoAgenda(models.Model):
    """Fecha en la agenda de UN usuario, asociada a una causa. Origen automático
    (detectada en un documento, con su recorte/imagen) o manual."""

    class Origen(models.TextChoices):
        AUTO = "auto", "Automática"
        MANUAL = "manual", "Manual"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="eventos_agenda")
    causa = models.ForeignKey(Causa, on_delete=models.CASCADE, related_name="eventos_agenda")
    fecha = models.DateField()
    tipo = models.CharField(max_length=40, help_text="audiencia, comparendo, remate, lanzamiento…")
    titulo = models.CharField(max_length=200, blank=True)
    descripcion = models.TextField(blank=True)
    origen = models.CharField(max_length=10, choices=Origen.choices, default=Origen.AUTO)
    fecha_relevante = models.ForeignKey(FechaRelevante, on_delete=models.SET_NULL, null=True, blank=True, related_name="eventos")
    activo = models.BooleanField(default=True)
    avisos_enviados = models.JSONField(default=list, blank=True, help_text="Días de anticipación ya avisados")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["fecha", "id"]
        indexes = [models.Index(fields=["user", "fecha"]), models.Index(fields=["causa"])]
        constraints = [models.UniqueConstraint(
            fields=["user", "causa", "fecha", "tipo", "origen"], name="uniq_evento_agenda")]
        verbose_name = "evento de agenda"
        verbose_name_plural = "eventos de agenda"

    def __str__(self) -> str:
        return f"{self.tipo} {self.fecha} — {self.user_id}"
