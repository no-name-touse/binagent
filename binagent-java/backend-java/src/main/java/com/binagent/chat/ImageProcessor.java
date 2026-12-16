package com.binagent.chat;

import com.binagent.common.ApiException;
import net.coobird.thumbnailator.Thumbnails;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Component;

import javax.imageio.ImageIO;
import javax.imageio.ImageReader;
import javax.imageio.stream.ImageInputStream;
import java.awt.image.BufferedImage;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.util.Iterator;
import java.util.Set;

/**
 * Validates uploaded images, strips EXIF/metadata by re-encoding to PNG,
 * and builds bounded <=256KB JPEG previews.
 */
@Component
public class ImageProcessor {

    public static final int MAX_IMAGE_BYTES = 8 * 1024 * 1024;
    public static final int MAX_PIXELS = 25_000_000;
    public static final int MAX_PREVIEW_BYTES = 256 * 1024;
    private static final Set<String> SUPPORTED_FORMATS = Set.of("png", "jpeg", "jpg", "webp");

    public record ValidatedImage(byte[] data, String mimeType, int width, int height) {}

    public ValidatedImage validateAndNormalize(byte[] rawBytes) {
        if (rawBytes == null || rawBytes.length == 0) {
            throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY, "图片损坏或格式不受支持");
        }
        if (rawBytes.length > MAX_IMAGE_BYTES) {
            throw new ApiException(HttpStatus.PAYLOAD_TOO_LARGE, "每张图片不能超过 8 MB");
        }
        try (ImageInputStream iis = ImageIO.createImageInputStream(new ByteArrayInputStream(rawBytes))) {
            Iterator<ImageReader> readers = ImageIO.getImageReaders(iis);
            if (!readers.hasNext()) {
                throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY, "仅支持静态 PNG、JPEG、WebP 图片");
            }
            ImageReader reader = readers.next();
            try {
                String fmt = reader.getFormatName().toLowerCase();
                if (!SUPPORTED_FORMATS.contains(fmt)) {
                    throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY, "仅支持静态 PNG、JPEG、WebP 图片");
                }
                reader.setInput(iis, true, true);
                if (reader.getNumImages(true) > 1) {
                    throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY, "仅支持静态 PNG、JPEG、WebP 图片");
                }
                int w = reader.getWidth(0);
                int h = reader.getHeight(0);
                if ((long) w * h > MAX_PIXELS) {
                    throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY, "图片不能超过 2500 万像素");
                }
                BufferedImage img = reader.read(0);
                // Re-encoding fresh pixels to PNG strips EXIF and source metadata.
                ByteArrayOutputStream out = new ByteArrayOutputStream();
                ImageIO.write(img, "png", out);
                byte[] normalized = out.toByteArray();
                if (normalized.length > MAX_IMAGE_BYTES) {
                    throw new ApiException(HttpStatus.PAYLOAD_TOO_LARGE, "处理后的图片超过大小限制");
                }
                return new ValidatedImage(normalized, "image/png", w, h);
            } finally {
                reader.dispose();
            }
        } catch (ApiException e) {
            throw e;
        } catch (IOException | RuntimeException e) {
            throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY, "图片损坏或格式不受支持");
        }
    }

    public byte[] makePreview(byte[] pngBytes) {
        try {
            BufferedImage source = ImageIO.read(new ByteArrayInputStream(pngBytes));
            if (source == null) {
                throw new IllegalArgumentException("Unreadable image bytes");
            }
            for (float quality : new float[]{0.78f, 0.65f, 0.50f}) {
                byte[] candidate = renderJpeg(source, 768, quality);
                if (candidate.length <= MAX_PREVIEW_BYTES) return candidate;
            }
            byte[] smaller = renderJpeg(source, 512, 0.50f);
            if (smaller.length > MAX_PREVIEW_BYTES) {
                throw new IllegalStateException("Preview exceeds byte limit");
            }
            return smaller;
        } catch (IOException e) {
            throw new IllegalStateException("Failed to generate preview", e);
        }
    }

    private byte[] renderJpeg(BufferedImage source, int maxEdge, float quality) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        Thumbnails.of(source)
                .size(maxEdge, maxEdge)
                .outputFormat("jpg")
                .outputQuality(quality)
                .toOutputStream(out);
        return out.toByteArray();
    }
}
