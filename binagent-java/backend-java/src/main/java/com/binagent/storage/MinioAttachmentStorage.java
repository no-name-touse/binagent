package com.binagent.storage;

import com.binagent.config.BinAgentProperties;
import io.minio.*;
import jakarta.annotation.PostConstruct;
import lombok.RequiredArgsConstructor;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Component;

import java.io.ByteArrayInputStream;
import java.io.InputStream;

@Component
@RequiredArgsConstructor
@ConditionalOnProperty(name = "binagent.minio.enabled", havingValue = "true")
public class MinioAttachmentStorage implements AttachmentStorage {

    private final BinAgentProperties properties;
    private MinioClient client;

    @PostConstruct
    public void init() throws Exception {
        var cfg = properties.getMinio();
        this.client = MinioClient.builder()
                .endpoint(cfg.getEndpoint())
                .credentials(cfg.getAccessKey(), cfg.getSecretKey())
                .build();
        boolean exists = client.bucketExists(BucketExistsArgs.builder().bucket(cfg.getBucket()).build());
        if (!exists) {
            client.makeBucket(MakeBucketArgs.builder().bucket(cfg.getBucket()).build());
        }
    }

    @Override
    public StoredObject save(String attachmentId, String variant, byte[] bytes, String contentType) {
        String key = attachmentId + "/" + variant;
        try (ByteArrayInputStream in = new ByteArrayInputStream(bytes)) {
            client.putObject(PutObjectArgs.builder()
                    .bucket(properties.getMinio().getBucket())
                    .object(key)
                    .stream(in, bytes.length, -1)
                    .contentType(contentType)
                    .build());
            // Do not duplicate large binaries in PostgreSQL when MinIO is active.
            return new StoredObject(key, null);
        } catch (Exception e) {
            throw new IllegalStateException("Failed to upload attachment to MinIO: " + key, e);
        }
    }

    @Override
    public byte[] load(String objectKey, byte[] fallbackBytes) {
        if (objectKey == null || objectKey.isBlank()) {
            return fallbackBytes;
        }
        try (InputStream in = client.getObject(GetObjectArgs.builder()
                .bucket(properties.getMinio().getBucket())
                .object(objectKey)
                .build())) {
            return in.readAllBytes();
        } catch (Exception e) {
            if (fallbackBytes != null) return fallbackBytes;
            throw new IllegalStateException("Failed to read attachment from MinIO: " + objectKey, e);
        }
    }
}
