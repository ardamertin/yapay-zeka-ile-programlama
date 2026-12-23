import math


def ortalama(notlar):
    if not notlar:
        raise ValueError("Not listesi boş olamaz")
    return sum(notlar) / len(notlar)


def standart_sapma(notlar):
    ort = ortalama(notlar)
    toplam = sum((n - ort) ** 2 for n in notlar)
    return math.sqrt(toplam / len(notlar))


def harf_notu(puan):
    if puan < 0 or puan > 100:
        return None
    if puan >= 85:
        return "A"
    if puan >= 70:
        return "B"
    if puan >= 50:
        return "C"
    return "F"


if __name__ == "__main__":
    sinif = [45, 72, 90]
    print(ortalama(sinif), standart_sapma(sinif))
    print([harf_notu(n) for n in sinif])
