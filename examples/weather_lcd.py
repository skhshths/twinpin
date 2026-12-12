"""Show temperature and humidity from a DHT11 on a 16x2 I2C LCD."""
from twinpin import DHT, LCD, sleep

sensor = DHT(4, model=11, nano=2)
lcd = LCD(address=0x27)

lcd.write_line("Weather station")

while True:
    t = sensor.temperature
    h = sensor.humidity
    lcd.write_line(f"{t:.1f}C  {h:.0f}% RH", row=1)
    print(f"temp={t:.1f} humidity={h:.0f}")
    sleep(2)