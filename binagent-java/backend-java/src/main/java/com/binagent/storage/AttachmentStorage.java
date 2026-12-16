package com.binagent.storage;

/**
 * Pluggable attachment binary storage (Database BYTEA by default, or MinIO when enabled).
 */
public interface AttachmentStorage {

    record StoredObject(String objectKey, byte[] inlineBytes) {}

    StoredObject save(String attachmentId, String variant, byte[] bytes, String contentType);

    byte[] load(String objectKey, byte[] fallbackBytes);
}
