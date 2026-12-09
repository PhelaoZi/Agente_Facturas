"""El enganche que deja la wiki al día después de tocar la base.

Lo que protegen estos tests es que el pipeline nunca se caiga por la wiki: la
plata ya está guardada cuando esto corre. Y que no se llame al script cuando
no hay nada que actualizar, porque regenerar las fichas de nadie igual
reescribe los índices.
"""
import subprocess

from scripts import _wiki


class Ejecutor:
    """Reemplaza a subprocess.run y anota con qué lo llamaron."""

    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr
        self.llamadas = []

    def __call__(self, cmd, **kwargs):
        self.llamadas.append(cmd)
        return self


def test_sin_ruts_no_corre_nada():
    eje = Ejecutor()
    assert _wiki.actualizar_fichas([], origen="test", ejecutar=eje) is True
    assert eje.llamadas == []


def test_ignora_vacios_y_repetidos():
    eje = Ejecutor()
    _wiki.actualizar_fichas(["76714223-4", "76714223-4", None, ""],
                            origen="test", ejecutar=eje)
    cmd = eje.llamadas[0]
    assert cmd[cmd.index("--ruts") + 1] == "76714223-4"


def test_pasa_los_ruts_separados_por_coma_y_el_origen():
    eje = Ejecutor()
    _wiki.actualizar_fichas(["76714223-4", "76081959-K"],
                            origen="conciliar_banco", ejecutar=eje)
    cmd = eje.llamadas[0]
    assert cmd[cmd.index("--ruts") + 1] == "76714223-4,76081959-K"
    assert cmd[cmd.index("--origen") + 1] == "conciliar_banco"
    assert cmd[1].endswith("wiki_update.py")


def test_si_el_script_falla_avisa_pero_no_revienta(capsys):
    eje = Ejecutor(returncode=1, stderr="psycopg2.OperationalError: no hay base")
    assert _wiki.actualizar_fichas(["76714223-4"], origen="test", ejecutar=eje) is False
    assert "no se actualizó" in capsys.readouterr().out


def test_si_se_cuelga_tampoco_revienta(capsys):
    def colgado(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, _wiki.TIMEOUT_SEG)

    assert _wiki.actualizar_fichas(["76714223-4"], origen="test",
                                   ejecutar=colgado) is False
    assert "No se pudo actualizar la wiki" in capsys.readouterr().out
