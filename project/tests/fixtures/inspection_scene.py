"""Generate a fictional, underexposed entrance for inspection checks."""

from io import BytesIO

from PIL import Image, ImageDraw


def dark_entrance_png() -> bytes:
    with Image.new("RGB", (768, 512)) as image, BytesIO() as output:
        draw = ImageDraw.Draw(image)
        for y in range(image.height):
            shade = 27 + y // 24
            draw.line((0, y, 767, y), fill=(shade, shade + 4, shade + 9))
        draw.polygon([(0, 374), (768, 350), (768, 512), (0, 512)], fill=(45, 46, 47))
        draw.polygon([(139, 512), (272, 359), (530, 349), (658, 512)], fill=(59, 58, 55))
        draw.polygon([(211, 213), (384, 98), (563, 195), (563, 209), (211, 228)], fill=(34, 28, 29))
        draw.polygon([(237, 216), (539, 198), (539, 346), (237, 356)], fill=(61, 57, 50))
        for x in (283, 463):
            draw.rectangle((x, 242, x + 46, 295), fill=(31, 37, 42), outline=(80, 74, 67), width=3)
        draw.polygon([(0, 272), (213, 254), (213, 373), (0, 408)], fill=(49, 48, 45))
        draw.polygon([(577, 237), (768, 231), (768, 369), (577, 352)], fill=(52, 50, 46))
        draw.polygon([(230, 271), (559, 255), (559, 360), (230, 383)], fill=(24, 28, 31))
        draw.line([(230, 271), (559, 255)], fill=(61, 64, 66), width=7)
        draw.line([(230, 380), (559, 358)], fill=(55, 58, 60), width=7)
        for x in range(239, 560, 13):
            offset = (x - 230) // 15
            draw.line((x, 271 - offset, x, 380 - offset), fill=(62, 66, 67), width=4)
        draw.line((394, 263, 394, 370), fill=(76, 78, 77), width=6)
        for left, top, right, bottom in ((190, 228, 240, 388), (550, 211, 599, 365)):
            draw.rectangle((left, top, right, bottom), fill=(70, 66, 57))
            draw.rectangle((left - 5, top - 7, right + 5, top + 4), fill=(81, 75, 64))
            draw.rectangle((right - 10, top + 5, right, bottom), fill=(48, 46, 44))
        draw.ellipse((565, 238, 575, 247), fill=(128, 99, 56))
        image.save(output, format="PNG")
        return output.getvalue()
