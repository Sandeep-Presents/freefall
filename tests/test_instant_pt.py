"""Instant commands in Brazilian Portuguese: each phrasing becomes the same
Intent as its English form, and anything that reads like a task still goes
to the model. No network, no model, no real input."""

import time

import pytest

from freefall import instant
from freefall.instant import Intent


@pytest.mark.parametrize(
    "text, english",
    [
        ("role para baixo", "scroll down"),
        ("Rola pra cima 5 vezes", "scroll up 5"),
        ("rolar a tela para baixo", "scroll down"),
        ("desce um pouco", "scroll down a bit"),
        ("sobe bastante", "scroll up a lot"),
        ("deslize para baixo mais", "scroll down more"),
        ("desce uma página", "scroll down a page"),
        ("sobe duas páginas", "scroll up two pages"),
        ("rolar para baixo meia página", "scroll down half a page"),
        ("página para baixo", "page down"),
        ("Página pra cima.", "page up"),
        ("próxima página", "another page"),
        ("mais uma página", "another page"),
        ("próxima aba", "next tab"),
        ("vá para a aba anterior", "previous tab"),
        ("mais zoom", "zoom in"),
        ("aumentar o zoom", "zoom in"),
        ("diminua o zoom", "zoom out"),
        ("clique", "click"),
        ("clica aqui", "click"),
        ("clique duplo", "double click"),
        ("dê um duplo clique", "double click"),
        ("clique com o botão direito", "right click"),
        ("aperte ctrl+t", "press ctrl+t"),
        ("pressione a tecla enter", "press enter"),
        ("tecle seta para baixo", "press down"),
        ("aperte espaço", "press space"),
        ('digite "oi, tudo bem?"', 'type "oi, tudo bem?"'),
        ("digite olá mundo", "type olá mundo"),
        ('escreva "olá"', 'type "olá"'),
        ("abra o Chrome", "open Chrome"),
        ("abrir o Bloco de Notas", "open Bloco de Notas"),
        ("abra a pasta Downloads", "open Downloads"),
        ("abre o aplicativo Spotify", "open Spotify"),
        ("abra google.com", "open google.com"),
        ("por favor, role para baixo", "scroll down"),
        ("role para baixo, por favor", "scroll down"),
        ("você pode rolar para baixo?", "scroll down"),
        ("pode abrir o Chrome por favor", "open Chrome"),
    ],
)
def test_portuguese_matches_like_english(text, english):
    pt = instant.match(text, platform="windows")
    assert pt is not None, text
    assert pt == instant.match(english, platform="windows")


@pytest.mark.parametrize(
    "text, english",
    [
        ("de novo", "again"),
        ("outra vez", "again"),
        ("mais", "more"),
        ("um pouco mais", "a little more"),
        ("mais um pouquinho", "a little more"),
    ],
)
def test_repeats_follow_a_recent_scroll(text, english):
    last = (100.0, 0, 360)
    assert instant.match(text, last_scroll=last, now=105.0) == instant.match(english, last_scroll=last, now=105.0)
    assert instant.match(text, last_scroll=last, now=200.0) is None
    assert instant.match(text) is None


@pytest.mark.parametrize(
    "text, english",
    [
        ("voltar", "go back"),
        ("volte uma página", "go back"),
        ("avançar", "go forward"),
        ("recarregar a página", "reload"),
        ("atualize", "reload"),
        ("abra uma nova aba", "new tab"),
        ("nova aba", "new tab"),
        ("abrir a barra de busca", "find"),
        ("procurar na página", "find"),
        ("desfazer", "undo"),
        ("desfaça isso", "undo"),
    ],
)
def test_shortcuts_in_a_browser_only_like_english(text, english):
    assert instant.match(text, platform="windows", app="chrome") == instant.match(
        english, platform="windows", app="chrome"
    )
    assert instant.match(text, platform="windows", app="chrome") is not None
    if english != "undo":
        assert instant.match(text, platform="windows", app="notepad") is None


@pytest.mark.parametrize(
    "text",
    [
        "abra o Chrome e pesquise gatos",
        "abra o arquivo no Word",
        "abra uma planilha",
        "digite uma resposta para a Ana",
        "digite obrigado, até amanhã",
        "role para baixo e clique em comprar",
        "role para baixo 500",
        "clique no botão Enviar",
        "clique em Salvar",
        "abrir",
        "digite",
        "por favor",
        "de novo",  # no scroll yet
        "digite minha senha",
        "digite o endereço da empresa",
        "digite obrigado à Ana",
        "escreva código python",  # compose, not type
        "abra isso",
        "abra a aba",
        "abra janela",
    ],
)
def test_portuguese_tasks_go_to_the_model(text):
    assert instant.match(text, platform="windows") is None


def test_english_is_unchanged():
    assert instant.match("open the Downloads folder") == Intent("open", text="Downloads")
    assert instant.match("type a reply to Anna") is None
    assert instant.match("scroll down") == Intent("scroll", dy=360)


def test_padded_portuguese_falls_through_promptly():
    gap = " " * 1900
    elapsed = []
    for _ in range(3):
        start = time.perf_counter()
        assert instant.match(f"role para baixo,{gap}por favor") == Intent("scroll", dy=360)
        assert instant.match(f"abra o Chrome{gap}e pesquise gatos") is None
        assert instant.match(f'digite "A{gap}B"') == Intent("type", text=f"A{gap}B")
        elapsed.append(time.perf_counter() - start)
    assert min(elapsed) < 0.05, elapsed


@pytest.mark.parametrize(
    "text",
    [
        "Abre una pestaña nueva.",
        "abre la carpeta de descargas",
        "Abre el navegador",
        "abra los ajustes",
        "abrir mis documentos",
        "abre Safari y busca gatos",
    ],
)
def test_spanish_open_is_not_read_as_portuguese(text):
    # "abre" is Spanish too: these go to the model, as before the Portuguese
    # grammar existed, instead of becoming `open "una pestaña nueva"`.
    for platform in ("windows", "macos", "linux"):
        assert instant.match(text, platform=platform) is None


def test_portuguese_open_still_works_next_to_spanish():
    assert instant.match("abra o Bloco de Notas", platform="windows") == instant.match(
        "open Bloco de Notas", platform="windows"
    )
