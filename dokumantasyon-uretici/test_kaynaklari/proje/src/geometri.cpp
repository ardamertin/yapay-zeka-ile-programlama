#include <iostream>
#include <stdexcept>

class Dikdortgen {
private:
    double en;
    double boy;

public:
    Dikdortgen(double en, double boy) : en(en), boy(boy) {
        if (en <= 0 || boy <= 0) {
            throw std::invalid_argument("Kenarlar pozitif olmali");
        }
    }

    double alan() const { return en * boy; }

    double cevre() const { return 2 * (en + boy); }

    bool kareMi() const { return en == boy; }
};

int main() {
    Dikdortgen d(3, 4);
    std::cout << d.alan() << " " << d.cevre() << " " << d.kareMi() << std::endl;
    return 0;
}
