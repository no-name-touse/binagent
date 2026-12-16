package com.binagent.storage;

import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Component;

@Component
@ConditionalOnProperty(name = "binagent.minio.enabled", havingValue = "false", matchIfMissing = true)
public class DatabaseAttachmentStorage implements AttachmentStorage {

    @Override
    public StoredObject save(String attachmentId, String variant, byte[] bytes, String contentType) {
        return new StoredObject(null, bytes);
    }

    @Override
    public byte[] load(String objectKey, byte[] fallbackBytes) {
        return fallbackBytes;
    }
}
