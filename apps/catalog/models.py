"""Data de referencia POR competencia.

En PJUD las cortes/juzgados y los combobox se comportan distinto por competencia,
por eso NO se comparten entre competencias y cada fila guarda su `pjud_value`
(el valor exacto del combobox del portal usado por el scraper).
"""
from django.db import models


class Competencia(models.Model):
    nombre = models.CharField(max_length=100)
    codigo = models.SlugField(max_length=40, unique=True, help_text="civil, penal, familia…")
    activa = models.BooleanField(default=True)

    class Meta:
        verbose_name = "competencia"
        verbose_name_plural = "competencias"

    def __str__(self) -> str:
        return self.nombre


class Corte(models.Model):
    competencia = models.ForeignKey(Competencia, on_delete=models.CASCADE, related_name="cortes")
    nombre = models.CharField(max_length=150)
    pjud_value = models.CharField(max_length=60, help_text="Valor del combobox en el portal PJUD")

    class Meta:
        unique_together = [("competencia", "pjud_value")]
        verbose_name = "corte"
        verbose_name_plural = "cortes"

    def __str__(self) -> str:
        return f"{self.nombre} [{self.competencia.codigo}]"


class Tribunal(models.Model):
    competencia = models.ForeignKey(Competencia, on_delete=models.CASCADE, related_name="tribunales")
    corte = models.ForeignKey(Corte, on_delete=models.CASCADE, related_name="tribunales")
    nombre = models.CharField(max_length=200)
    pjud_value = models.CharField(max_length=60)

    class Meta:
        unique_together = [("competencia", "corte", "pjud_value")]
        verbose_name = "tribunal"
        verbose_name_plural = "tribunales"

    def __str__(self) -> str:
        return self.nombre


class LibroTipo(models.Model):
    competencia = models.ForeignKey(Competencia, on_delete=models.CASCADE, related_name="libros")
    nombre = models.CharField(max_length=60, help_text="C, V, Z…")
    pjud_value = models.CharField(max_length=60)

    class Meta:
        unique_together = [("competencia", "pjud_value")]
        verbose_name = "tipo de libro"
        verbose_name_plural = "tipos de libro"

    def __str__(self) -> str:
        return f"{self.nombre} [{self.competencia.codigo}]"
