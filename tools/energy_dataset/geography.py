from dataclasses import dataclass


@dataclass(frozen=True)
class LocationSeed:
    location_id: str
    region_code: str
    region_name: str
    federal_district: str
    settlement_name: str
    settlement_type: str
    settlement_tier: str
    climate_profile: str
    latitude: float
    longitude: float
    annual_mean_temp_c: float
    annual_temp_amp_c: float
    missingness_profile: str
    base_tariff_rub_per_gcal: float
    base_weight: float


@dataclass(frozen=True)
class RegionMeta:
    region_code: str
    region_name: str
    federal_district: str
    filial_id: str
    filial_name: str
    missingness_profile: str
    base_tariff_rub_per_gcal: float


REGIONS: dict[str, RegionMeta] = {
    "77": RegionMeta("77", "г. Москва", "Центральный", "FIL-77", "УФПС г. Москвы (синт.)", "profile_envelopes", 2580.0),
    "50": RegionMeta("50", "Московская область", "Центральный", "FIL-50", "УФПС Московской области (синт.)", "profile_envelopes", 2490.0),
    "78": RegionMeta("78", "г. Санкт-Петербург", "Северо-Западный", "FIL-78", "УФПС г. Санкт-Петербурга (синт.)", "profile_geometry", 2290.0),
    "47": RegionMeta("47", "Ленинградская область", "Северо-Западный", "FIL-47", "УФПС Ленинградской области (синт.)", "profile_geometry", 2420.0),
    "35": RegionMeta("35", "Вологодская область", "Северо-Западный", "FIL-35", "УФПС Вологодской области (синт.)", "profile_geometry", 2310.0),
    "29": RegionMeta("29", "Архангельская область", "Северо-Западный", "FIL-29", "УФПС Архангельской области (синт.)", "profile_automation", 2680.0),
    "51": RegionMeta("51", "Мурманская область", "Северо-Западный", "FIL-51", "УФПС Мурманской области (синт.)", "profile_automation", 2940.0),
    "11": RegionMeta("11", "Республика Коми", "Северо-Западный", "FIL-11", "УФПС Республики Коми (синт.)", "profile_automation", 2520.0),
    "39": RegionMeta("39", "Калининградская область", "Северо-Западный", "FIL-39", "УФПС Калининградской области (синт.)", "profile_envelopes", 2610.0),
    "76": RegionMeta("76", "Ярославская область", "Центральный", "FIL-76", "УФПС Ярославской области (синт.)", "profile_materials", 2240.0),
    "52": RegionMeta("52", "Нижегородская область", "Приволжский", "FIL-52", "УФПС Нижегородской области (синт.)", "profile_materials", 2360.0),
    "16": RegionMeta("16", "Республика Татарстан", "Приволжский", "FIL-16", "УФПС Республики Татарстан (синт.)", "profile_materials", 2180.0),
    "63": RegionMeta("63", "Самарская область", "Приволжский", "FIL-63", "УФПС Самарской области (синт.)", "profile_areas", 2210.0),
    "64": RegionMeta("64", "Саратовская область", "Приволжский", "FIL-64", "УФПС Саратовской области (синт.)", "profile_areas", 2150.0),
    "36": RegionMeta("36", "Воронежская область", "Центральный", "FIL-36", "УФПС Воронежской области (синт.)", "profile_envelopes", 2190.0),
    "61": RegionMeta("61", "Ростовская область", "Южный", "FIL-61", "УФПС Ростовской области (синт.)", "profile_areas", 2340.0),
    "23": RegionMeta("23", "Краснодарский край", "Южный", "FIL-23", "УФПС Краснодарского края (синт.)", "profile_areas", 2460.0),
    "26": RegionMeta("26", "Ставропольский край", "Северо-Кавказский", "FIL-26", "УФПС Ставропольского края (синт.)", "profile_areas", 2390.0),
    "34": RegionMeta("34", "Волгоградская область", "Южный", "FIL-34", "УФПС Волгоградской области (синт.)", "profile_materials", 2270.0),
    "59": RegionMeta("59", "Пермский край", "Приволжский", "FIL-59", "УФПС Пермского края (синт.)", "profile_geometry", 2280.0),
    "66": RegionMeta("66", "Свердловская область", "Уральский", "FIL-66", "УФПС Свердловской области (синт.)", "profile_automation", 2250.0),
    "74": RegionMeta("74", "Челябинская область", "Уральский", "FIL-74", "УФПС Челябинской области (синт.)", "profile_automation", 2140.0),
    "72": RegionMeta("72", "Тюменская область", "Уральский", "FIL-72", "УФПС Тюменской области (синт.)", "profile_geometry", 2090.0),
    "86": RegionMeta("86", "Ханты-Мансийский автономный округ — Югра", "Уральский", "FIL-86", "УФПС ХМАО — Югры (синт.)", "profile_automation", 2540.0),
    "54": RegionMeta("54", "Новосибирская область", "Сибирский", "FIL-54", "УФПС Новосибирской области (синт.)", "profile_materials", 2080.0),
    "55": RegionMeta("55", "Омская область", "Сибирский", "FIL-55", "УФПС Омской области (синт.)", "profile_materials", 2120.0),
    "24": RegionMeta("24", "Красноярский край", "Сибирский", "FIL-24", "УФПС Красноярского края (синт.)", "profile_envelopes", 2230.0),
    "38": RegionMeta("38", "Иркутская область", "Сибирский", "FIL-38", "УФПС Иркутской области (синт.)", "profile_envelopes", 1960.0),
    "14": RegionMeta("14", "Республика Саха (Якутия)", "Дальневосточный", "FIL-14", "УФПС Республики Саха (Якутия) (синт.)", "profile_automation", 3380.0),
    "25": RegionMeta("25", "Приморский край", "Дальневосточный", "FIL-25", "УФПС Приморского края (синт.)", "profile_areas", 2890.0),
}

_RAW_SETTLEMENTS = (
    ("77", "Москва", "город", "megacity", "temperate_continental", 55.7558, 37.6173, 5.8, 14.2, 95.0),
    ("50", "Подольск", "город", "medium_city", "temperate_continental", 55.4312, 37.5447, 5.5, 14.3, 22.0),
    ("50", "Химки", "город", "medium_city", "temperate_continental", 55.8894, 37.4449, 5.5, 14.3, 20.0),
    ("50", "Коломна", "город", "medium_city", "temperate_continental", 55.0939, 38.7681, 5.6, 14.5, 16.0),
    ("50", "Сергиев Посад", "город", "small_town", "temperate_continental", 56.3153, 38.1360, 5.0, 14.5, 13.0),
    ("50", "Одинцово", "город", "medium_city", "temperate_continental", 55.6789, 37.2639, 5.4, 14.2, 18.0),
    ("78", "Санкт-Петербург", "город", "megacity", "temperate_humid", 59.9343, 30.3351, 5.4, 12.2, 78.0),
    ("47", "Гатчина", "город", "medium_city", "temperate_humid", 59.5764, 30.1283, 5.0, 12.4, 15.0),
    ("47", "Выборг", "город", "small_town", "temperate_humid", 60.7104, 28.7498, 4.7, 12.3, 12.0),
    ("47", "Тихвин", "город", "small_town", "temperate_humid", 59.6439, 33.5419, 4.3, 13.4, 11.0),
    ("47", "Кингисепп", "город", "small_town", "temperate_humid", 59.3733, 28.6133, 4.9, 12.2, 9.0),
    ("35", "Вологда", "город", "large_city", "continental_moderate", 59.2205, 39.8915, 3.6, 14.8, 34.0),
    ("35", "Череповец", "город", "large_city", "continental_moderate", 59.1226, 37.9034, 3.8, 14.6, 26.0),
    ("35", "Шексна", "пгт", "rural_settlement", "continental_moderate", 59.2097, 38.5106, 3.7, 14.6, 7.0),
    ("35", "Великий Устюг", "город", "small_town", "continental_cold", 60.7586, 46.3042, 2.3, 15.8, 10.0),
    ("29", "Архангельск", "город", "large_city", "subarctic_maritime", 64.5399, 40.5158, 1.4, 14.4, 29.0),
    ("29", "Северодвинск", "город", "medium_city", "subarctic_maritime", 64.5635, 39.8302, 1.5, 14.1, 18.0),
    ("29", "Котлас", "город", "small_town", "continental_cold", 61.2554, 46.6524, 2.0, 15.6, 11.0),
    ("29", "Холмогоры", "село", "rural_settlement", "subarctic_maritime", 64.2292, 41.6531, 1.3, 14.6, 6.0),
    ("51", "Мурманск", "город", "large_city", "arctic_subarctic", 68.9707, 33.0750, 0.4, 11.4, 26.0),
    ("51", "Апатиты", "город", "small_town", "arctic_subarctic", 67.5676, 33.4031, -0.5, 12.6, 10.0),
    ("51", "Мончегорск", "город", "small_town", "arctic_subarctic", 67.9397, 32.8744, -0.4, 12.5, 9.0),
    ("11", "Сыктывкар", "город", "large_city", "continental_cold", 61.6688, 50.8365, 1.3, 16.0, 26.0),
    ("11", "Ухта", "город", "medium_city", "continental_cold", 63.5671, 53.6835, -0.4, 16.5, 13.0),
    ("11", "Воркута", "город", "small_town", "arctic_subarctic", 67.4988, 64.0525, -5.6, 16.4, 10.0),
    ("39", "Калининград", "город", "large_city", "maritime_mild", 54.7104, 20.4522, 8.1, 10.3, 30.0),
    ("39", "Советск", "город", "small_town", "maritime_mild", 55.0839, 21.8785, 7.6, 10.6, 9.0),
    ("39", "Черняховск", "город", "small_town", "maritime_mild", 54.6335, 21.8156, 7.7, 10.7, 9.0),
    ("76", "Ярославль", "город", "large_city", "temperate_continental", 57.6261, 39.8845, 4.3, 14.6, 36.0),
    ("76", "Рыбинск", "город", "medium_city", "temperate_continental", 58.0486, 38.8583, 4.2, 14.5, 19.0),
    ("76", "Углич", "город", "small_town", "temperate_continental", 57.5276, 38.3317, 4.4, 14.4, 9.0),
    ("76", "Переславль-Залесский", "город", "small_town", "temperate_continental", 56.7364, 38.8555, 4.6, 14.4, 9.0),
    ("52", "Нижний Новгород", "город", "large_city", "temperate_continental", 56.3269, 44.0059, 4.9, 15.2, 52.0),
    ("52", "Дзержинск", "город", "medium_city", "temperate_continental", 56.2389, 43.4614, 4.8, 15.1, 20.0),
    ("52", "Арзамас", "город", "small_town", "temperate_continental", 55.3949, 43.8408, 4.7, 15.2, 12.0),
    ("52", "Дивеево", "село", "rural_settlement", "temperate_continental", 55.0439, 43.2414, 4.6, 15.3, 6.0),
    ("16", "Казань", "город", "large_city", "continental_moderate", 55.7961, 49.1064, 4.8, 15.8, 50.0),
    ("16", "Набережные Челны", "город", "large_city", "continental_moderate", 55.7436, 52.3958, 4.4, 16.0, 28.0),
    ("16", "Альметьевск", "город", "medium_city", "continental_moderate", 54.9014, 52.2971, 4.3, 16.1, 16.0),
    ("16", "Елабуга", "город", "small_town", "continental_moderate", 55.7574, 52.0494, 4.4, 16.0, 10.0),
    ("63", "Самара", "город", "large_city", "continental_moderate", 53.1959, 50.1002, 5.7, 16.2, 46.0),
    ("63", "Тольятти", "город", "large_city", "continental_moderate", 53.5078, 49.4204, 5.5, 16.1, 32.0),
    ("63", "Сызрань", "город", "medium_city", "continental_moderate", 53.1557, 48.4681, 5.6, 16.0, 15.0),
    ("64", "Саратов", "город", "large_city", "continental_moderate", 51.5336, 46.0343, 6.9, 15.8, 36.0),
    ("64", "Энгельс", "город", "medium_city", "continental_moderate", 51.4855, 46.1267, 6.9, 15.8, 18.0),
    ("64", "Балаково", "город", "medium_city", "continental_moderate", 52.0278, 47.8007, 6.4, 16.0, 16.0),
    ("36", "Воронеж", "город", "large_city", "temperate_continental", 51.6608, 39.2003, 7.1, 14.3, 42.0),
    ("36", "Борисоглебск", "город", "small_town", "temperate_continental", 51.3676, 42.0853, 7.0, 14.8, 10.0),
    ("36", "Россошь", "город", "small_town", "temperate_continental", 50.1972, 39.5754, 7.8, 14.2, 10.0),
    ("61", "Ростов-на-Дону", "город", "large_city", "southern_mild", 47.2357, 39.7015, 10.1, 13.6, 45.0),
    ("61", "Таганрог", "город", "medium_city", "southern_mild", 47.2362, 38.8969, 10.3, 13.3, 20.0),
    ("61", "Шахты", "город", "medium_city", "southern_mild", 47.7089, 40.2144, 9.7, 13.9, 16.0),
    ("61", "Волгодонск", "город", "medium_city", "southern_mild", 47.5136, 42.1514, 9.8, 14.2, 14.0),
    ("23", "Краснодар", "город", "large_city", "southern_mild", 45.0355, 38.9753, 12.2, 12.2, 44.0),
    ("23", "Сочи", "город", "large_city", "southern_mild", 43.5855, 39.7231, 14.5, 9.4, 28.0),
    ("23", "Новороссийск", "город", "medium_city", "southern_mild", 44.7239, 37.7689, 13.1, 10.8, 22.0),
    ("23", "Армавир", "город", "medium_city", "southern_mild", 44.9959, 41.1257, 11.4, 12.4, 16.0),
    ("26", "Ставрополь", "город", "large_city", "southern_mild", 45.0445, 41.9691, 9.6, 12.6, 28.0),
    ("26", "Пятигорск", "город", "medium_city", "southern_mild", 44.0486, 43.0594, 9.8, 12.2, 16.0),
    ("26", "Невинномысск", "город", "medium_city", "southern_mild", 44.6378, 41.9383, 10.4, 12.4, 13.0),
    ("34", "Волгоград", "город", "large_city", "southern_mild", 48.7080, 44.5133, 8.8, 15.1, 40.0),
    ("34", "Волжский", "город", "medium_city", "southern_mild", 48.7858, 44.7797, 8.8, 15.1, 20.0),
    ("34", "Камышин", "город", "medium_city", "southern_mild", 50.0983, 45.4167, 7.6, 15.4, 12.0),
    ("59", "Пермь", "город", "large_city", "continental_cold", 58.0105, 56.2294, 2.7, 15.8, 44.0),
    ("59", "Березники", "город", "medium_city", "continental_cold", 59.4091, 56.8203, 1.9, 16.0, 15.0),
    ("59", "Соликамск", "город", "small_town", "continental_cold", 59.6316, 56.7685, 1.8, 16.1, 11.0),
    ("59", "Чайковский", "город", "small_town", "continental_moderate", 56.7676, 54.1135, 3.2, 15.7, 10.0),
    ("66", "Екатеринбург", "город", "large_city", "continental_cold", 56.8389, 60.6057, 3.0, 15.8, 54.0),
    ("66", "Нижний Тагил", "город", "large_city", "continental_cold", 57.9101, 59.9813, 2.2, 16.0, 24.0),
    ("66", "Каменск-Уральский", "город", "medium_city", "continental_cold", 56.4149, 61.9189, 2.9, 16.1, 16.0),
    ("66", "Серов", "город", "small_town", "continental_cold", 59.6033, 60.5787, 1.3, 16.5, 10.0),
    ("74", "Челябинск", "город", "large_city", "continental_cold", 55.1644, 61.4368, 3.4, 16.2, 46.0),
    ("74", "Магнитогорск", "город", "large_city", "continental_cold", 53.4072, 58.9791, 3.2, 16.4, 26.0),
    ("74", "Златоуст", "город", "medium_city", "continental_cold", 55.1711, 59.6508, 2.1, 15.9, 14.0),
    ("74", "Миасс", "город", "medium_city", "continental_cold", 55.0450, 60.1083, 2.6, 16.0, 14.0),
    ("72", "Тюмень", "город", "large_city", "continental_cold", 57.1522, 65.5272, 2.3, 16.8, 36.0),
    ("72", "Тобольск", "город", "medium_city", "continental_cold", 58.1981, 68.2546, 0.9, 17.2, 13.0),
    ("72", "Уват", "село", "rural_settlement", "continental_cold", 59.1436, 68.8947, 0.3, 17.5, 6.0),
    ("86", "Сургут", "город", "large_city", "subarctic_continental", 61.2540, 73.3962, -1.7, 18.2, 26.0),
    ("86", "Нижневартовск", "город", "medium_city", "subarctic_continental", 60.9344, 76.5531, -2.1, 18.5, 20.0),
    ("86", "Ханты-Мансийск", "город", "medium_city", "subarctic_continental", 61.0042, 69.0019, -1.3, 18.0, 14.0),
    ("54", "Новосибирск", "город", "large_city", "continental_cold", 55.0084, 82.9357, 1.8, 17.8, 56.0),
    ("54", "Бердск", "город", "medium_city", "continental_cold", 54.7581, 83.0967, 1.8, 17.8, 14.0),
    ("54", "Искитим", "город", "small_town", "continental_cold", 54.6367, 83.3044, 1.7, 17.9, 10.0),
    ("55", "Омск", "город", "large_city", "continental_cold", 54.9885, 73.3242, 2.1, 17.8, 44.0),
    ("55", "Тара", "город", "small_town", "continental_cold", 56.8944, 74.3710, 0.9, 18.0, 8.0),
    ("55", "Калачинск", "город", "small_town", "continental_cold", 55.0528, 74.5758, 1.8, 18.0, 8.0),
    ("24", "Красноярск", "город", "large_city", "continental_cold", 56.0153, 92.8932, 1.6, 17.4, 44.0),
    ("24", "Норильск", "город", "medium_city", "arctic_subarctic", 69.3558, 88.1893, -9.6, 20.4, 14.0),
    ("24", "Ачинск", "город", "medium_city", "continental_cold", 56.2694, 90.4993, 1.0, 17.6, 12.0),
    ("24", "Емельяново", "пгт", "rural_settlement", "continental_cold", 56.1681, 92.6775, 1.3, 17.6, 6.0),
    ("38", "Иркутск", "город", "large_city", "continental_cold", 52.2869, 104.3050, 1.0, 17.6, 36.0),
    ("38", "Братск", "город", "medium_city", "subarctic_continental", 56.1514, 101.6342, -1.6, 18.4, 18.0),
    ("38", "Ангарск", "город", "medium_city", "continental_cold", 52.5444, 103.8883, 0.8, 17.7, 18.0),
    ("38", "Листвянка", "пгт", "rural_settlement", "continental_cold", 51.8533, 104.8714, 0.5, 15.8, 6.0),
    ("14", "Якутск", "город", "large_city", "extreme_continental", 62.0355, 129.6755, -8.8, 28.4, 24.0),
    ("14", "Нерюнгри", "город", "small_town", "extreme_continental", 56.6584, 124.7250, -7.2, 23.8, 10.0),
    ("25", "Владивосток", "город", "large_city", "far_east_monsoon", 43.1155, 131.8855, 4.9, 15.8, 34.0),
    ("25", "Уссурийск", "город", "medium_city", "far_east_monsoon", 43.8029, 131.9458, 4.0, 17.4, 16.0),
    ("25", "Находка", "город", "medium_city", "far_east_monsoon", 42.8241, 132.8928, 5.7, 14.8, 14.0),
)


def build_location_catalog() -> tuple[LocationSeed, ...]:
    items: list[LocationSeed] = []
    for index, entry in enumerate(_RAW_SETTLEMENTS, start=1):
        (
            region_code,
            settlement_name,
            settlement_type,
            settlement_tier,
            climate_profile,
            latitude,
            longitude,
            annual_mean_temp_c,
            annual_temp_amp_c,
            base_weight,
        ) = entry
        region = REGIONS[region_code]
        items.append(
            LocationSeed(
                location_id=f"LOC-{index:03d}",
                region_code=region.region_code,
                region_name=region.region_name,
                federal_district=region.federal_district,
                settlement_name=settlement_name,
                settlement_type=settlement_type,
                settlement_tier=settlement_tier,
                climate_profile=climate_profile,
                latitude=latitude,
                longitude=longitude,
                annual_mean_temp_c=annual_mean_temp_c,
                annual_temp_amp_c=annual_temp_amp_c,
                missingness_profile=region.missingness_profile,
                base_tariff_rub_per_gcal=region.base_tariff_rub_per_gcal,
                base_weight=base_weight,
            )
        )
    return tuple(items)


LOCATIONS_CATALOG: tuple[LocationSeed, ...] = build_location_catalog()
