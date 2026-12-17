"""Continuous dictation across Android silence timeouts."""

import flet as ft
from flet_stt import FletStt, SttResult, SttErrorData, SttStatus


def main(page: ft.Page):
    stt = FletStt()

    result = ft.Text("", size=16, selectable=True)
    status_text = ft.Text("idle", size=12, color=ft.Colors.GREY_600)

    def on_result(e):
        r = SttResult(e)
        if r.final and r.text.strip():
            result.value = r.transcript
            page.update()

    def on_status(e):
        status_text.value = SttStatus(e).status
        page.update()

    def on_error(e):
        status_text.value = SttErrorData(e).error
        page.update()

    stt.on_result = on_result
    stt.on_status = on_status
    stt.on_error = on_error

    async def start(e):
        result.value = ""
        page.update()
        if await stt.initialize():
            await stt.listen(continuous=True, partial_results=False, listen_mode="dictation")

    async def stop(e):
        await stt.stop()

    page.add(
        ft.Column(
            [
                ft.Text("Continuous dictation", size=20, weight="bold"),
                status_text,
                ft.Container(height=10),
                result,
                ft.Container(height=20),
                ft.Row(
                    [
                        ft.Button(content="Start", on_click=start),
                        ft.Button(content="Stop", on_click=stop),
                    ],
                    alignment=ft.MainAxisAlignment.CENTER,
                ),
            ],
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        ),
    )


ft.run(main)
