from app.availability import _combine, _parse_amediateka, _parse_justwatch, _parse_kinopoisk


def test_justwatch_only_marks_exact_okko_result_available():
    result = """«Назад в будущее 1985»: найдено 2
- Назад в будущее / Back to the Future (1985)
    подписка: [Okko](https://okko.tv/movie/back-to-the-future)
- Назад в будущее 2 / Back to the Future Part II (1989)
    подписка: [Okko](https://okko.tv/movie/back-to-the-future-2)
"""
    status = _parse_justwatch(result, "Назад в будущее", 1985)
    assert status == {"status": "available", "url": "https://okko.tv/movie/back-to-the-future"}
    assert _parse_justwatch(result, "Назад в будущее", 1990)["status"] == "unknown"


def test_primary_sources_parse_status_and_do_not_confuse_other_titles():
    kinopoisk = "Кинопоиск:\n- «Интерстеллар» (Interstellar, 2014): ❌ в онлайн-кинотеатре недоступен https://www.kinopoisk.ru/film/1/\n- «Интерстеллар 2» (2025): ✅ доступен (по подписке)"
    amediateka = "Амедиатека:\n- «Интерстеллар 2» (2025): ✅ есть в Амедиатеке https://www.amediateka.ru/watch/other\n"
    assert _parse_kinopoisk(kinopoisk, "Интерстеллар", 2014)["status"] == "unavailable"
    assert _parse_amediateka(amediateka, "Интерстеллар", 2014)["status"] == "unknown"


def test_combiner_marks_unverified_services_unknown():
    result = _combine("Сталкер", 1979, {"where_to_watch": None, "check_kinopoisk": None, "check_amediateka": None})
    assert result["status"] == "unknown"
    assert all(service["status"] == "unknown" for service in result["services"])
