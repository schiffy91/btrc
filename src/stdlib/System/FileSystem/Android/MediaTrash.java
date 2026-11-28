package dev.btrc.filesystem;

import android.app.Activity;
import android.app.PendingIntent;
import android.content.ContentResolver;
import android.content.ContentUris;
import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.MediaStore;

import java.io.File;
import java.nio.charset.StandardCharsets;
import java.util.Collections;

/** Android's trash is a property of a MediaStore item. App-private paths have no system trash. */
public final class MediaTrash {
    private static volatile ContentResolver resolver;

    private MediaTrash() {}

    /** Call from the host after loading the BTRC library. */
    public static synchronized void install(Context context) {
        resolver = context.getApplicationContext().getContentResolver();
        try {
            nativeInstall();
        } catch (UnsatisfiedLinkError absent) {
            // The Android activity also hosts programs built without FileSystem.moveToTrash.
        }
    }

    private static native void nativeInstall();

    private static Uri item(String path) {
        if (Build.VERSION.SDK_INT < 30) {
            throw new UnsupportedOperationException("MediaStore.IS_TRASHED requires Android 11");
        }
        if (path.startsWith("content://")) {
            Uri uri = Uri.parse(path);
            if (!MediaStore.AUTHORITY.equals(uri.getAuthority()) || ContentUris.parseId(uri) < 0) {
                throw new IllegalArgumentException("Expected an individual MediaStore item URI");
            }
            return uri;
        }
        Uri files = MediaStore.Files.getContentUri(MediaStore.VOLUME_EXTERNAL);
        String[] projection = {MediaStore.MediaColumns._ID, MediaStore.MediaColumns.VOLUME_NAME,
                               MediaStore.Files.FileColumns.MEDIA_TYPE};
        String[] args = {new File(path).getAbsolutePath()};
        try (Cursor cursor = resolver.query(files, projection, MediaStore.MediaColumns.DATA + " = ?", args, null)) {
            if (cursor == null || !cursor.moveToFirst()) {
                throw new IllegalArgumentException("This path has no visible MediaStore item; Android has no trash for arbitrary paths");
            }
            String volume = cursor.getString(1);
            Uri collection;
            switch (cursor.getInt(2)) {
                case MediaStore.Files.FileColumns.MEDIA_TYPE_IMAGE:
                    collection = MediaStore.Images.Media.getContentUri(volume);
                    break;
                case MediaStore.Files.FileColumns.MEDIA_TYPE_VIDEO:
                    collection = MediaStore.Video.Media.getContentUri(volume);
                    break;
                case MediaStore.Files.FileColumns.MEDIA_TYPE_AUDIO:
                    collection = MediaStore.Audio.Media.getContentUri(volume);
                    break;
                default:
                    collection = MediaStore.Files.getContentUri(volume);
            }
            return ContentUris.withAppendedId(collection, cursor.getLong(0));
        }
    }

    /** A host uses this request for a media item the calling app cannot modify itself.
     * RESULT_OK in onActivityResult means the system has completed the move. */
    public static PendingIntent request(Context context, Uri mediaItem) {
        if (Build.VERSION.SDK_INT < 30) throw new UnsupportedOperationException("MediaStore.createTrashRequest requires Android 11");
        return MediaStore.createTrashRequest(context.getContentResolver(), Collections.singletonList(mediaItem), true);
    }

    public static void request(Activity activity, String path, int requestCode) throws android.content.IntentSender.SendIntentException {
        activity.startIntentSenderForResult(request(activity, item(path)).getIntentSender(), requestCode, null, 0, 0, 0);
    }

    /* Ordinary UTF-8 bytes cross JNI, including supplementary Unicode code points. */
    private static byte[] move(byte[] path) {
        Uri uri = item(new String(path, StandardCharsets.UTF_8));
        ContentValues values = new ContentValues();
        values.put(MediaStore.MediaColumns.IS_TRASHED, 1);
        if (resolver.update(uri, values, null, null) != 1) throw new IllegalStateException("MediaStore did not trash the item");
        // Some providers publish the new filesystem path. Failure to read it leaves the move successful.
        Bundle query = new Bundle();
        query.putInt(MediaStore.QUERY_ARG_MATCH_TRASHED, MediaStore.MATCH_INCLUDE);
        try (Cursor cursor = resolver.query(uri, new String[]{MediaStore.MediaColumns.DATA}, query, null)) {
            if (cursor != null && cursor.moveToFirst() && !cursor.isNull(0)) return cursor.getString(0).getBytes(StandardCharsets.UTF_8);
        } catch (RuntimeException ignored) {}
        return null;
    }
}
