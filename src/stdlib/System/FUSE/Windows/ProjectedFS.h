#ifndef BTRC_PROJECTED_FS_H
#define BTRC_PROJECTED_FS_H
#include <windows.h>
/* MinGW does not ship projectedfslib.h. These declarations cover the dynamically
 * loaded Windows 10 1809 ABI. The Windows SDK supplies the originals. */
#if __has_include(<projectedfslib.h>) && defined(_WIN32_WINNT_WIN10_RS5) && _WIN32_WINNT >= _WIN32_WINNT_WIN10_RS5
#include <projectedfslib.h>
#else
typedef void *PRJ_NAMESPACE_VIRTUALIZATION_CONTEXT;
typedef void *PRJ_DIR_ENTRY_BUFFER_HANDLE;
typedef struct {
    UINT8 ProviderID[128], ContentID[128];
} PRJ_PLACEHOLDER_VERSION_INFO;
typedef struct {
    BOOLEAN IsDirectory;
    INT64 FileSize;
    LARGE_INTEGER CreationTime, LastAccessTime, LastWriteTime, ChangeTime;
    UINT32 FileAttributes;
} PRJ_FILE_BASIC_INFO;
typedef struct {
    PRJ_FILE_BASIC_INFO FileBasicInfo;
    UINT32 offsets[6];
    PRJ_PLACEHOLDER_VERSION_INFO VersionInfo;
    UINT8 VariableData[1];
} PRJ_PLACEHOLDER_INFO;
typedef struct {
    UINT32 Size, Flags;
    PRJ_NAMESPACE_VIRTUALIZATION_CONTEXT NamespaceVirtualizationContext;
    INT32 CommandId;
    GUID FileId, DataStreamId;
    PCWSTR FilePathName;
    PRJ_PLACEHOLDER_VERSION_INFO *VersionInfo;
    UINT32 TriggeringProcessId;
    PCWSTR TriggeringProcessImageFileName;
    void *InstanceContext;
} PRJ_CALLBACK_DATA;
typedef int PRJ_NOTIFICATION;
typedef union {
    UINT32 mask;
    BOOLEAN modified;
} PRJ_NOTIFICATION_PARAMETERS;
typedef struct {
    UINT32 NotificationBitMask;
    PCWSTR NotificationRoot;
} PRJ_NOTIFICATION_MAPPING;
typedef struct {
    UINT32 Flags, PoolThreadCount, ConcurrentThreadCount;
    PRJ_NOTIFICATION_MAPPING *NotificationMappings;
    UINT32 NotificationMappingsCount;
} PRJ_STARTVIRTUALIZING_OPTIONS;
typedef struct {
    GUID InstanceID;
    UINT32 WriteAlignment;
} PRJ_VIRTUALIZATION_INSTANCE_INFO;
typedef int PRJ_UPDATE_TYPES;
typedef int PRJ_UPDATE_FAILURE_CAUSES;
typedef int PRJ_FILE_STATE;
enum {
    PRJ_FILE_STATE_PLACEHOLDER = 1,
    PRJ_FILE_STATE_HYDRATED_PLACEHOLDER = 2,
    PRJ_FILE_STATE_DIRTY_PLACEHOLDER = 4,
    PRJ_FILE_STATE_FULL = 8,
    PRJ_FILE_STATE_TOMBSTONE = 16,
    PRJ_CB_DATA_FLAG_ENUM_RESTART_SCAN = 1,
    PRJ_CB_DATA_FLAG_ENUM_RETURN_SINGLE_ENTRY = 2,
    PRJ_UPDATE_ALLOW_READ_ONLY = 0x20,
    PRJ_NOTIFY_PRE_DELETE = 0x10,
    PRJ_NOTIFY_PRE_RENAME = 0x20,
    PRJ_NOTIFY_PRE_SET_HARDLINK = 0x40,
    PRJ_NOTIFY_FILE_PRE_CONVERT_TO_FULL = 0x1000
};
typedef struct {
    HRESULT(CALLBACK *StartDirectoryEnumerationCallback)(const PRJ_CALLBACK_DATA *, const GUID *);
    HRESULT(CALLBACK *EndDirectoryEnumerationCallback)(const PRJ_CALLBACK_DATA *, const GUID *);
    HRESULT(CALLBACK *GetDirectoryEnumerationCallback)(const PRJ_CALLBACK_DATA *, const GUID *, PCWSTR,
                                                       PRJ_DIR_ENTRY_BUFFER_HANDLE);
    HRESULT(CALLBACK *GetPlaceholderInfoCallback)(const PRJ_CALLBACK_DATA *);
    HRESULT(CALLBACK *GetFileDataCallback)(const PRJ_CALLBACK_DATA *, UINT64, UINT32);
    HRESULT(CALLBACK *QueryFileNameCallback)(const PRJ_CALLBACK_DATA *);
    HRESULT(CALLBACK *NotificationCallback)(const PRJ_CALLBACK_DATA *, BOOLEAN, PRJ_NOTIFICATION, PCWSTR,
                                            PRJ_NOTIFICATION_PARAMETERS *);
    void(CALLBACK *CancelCommandCallback)(const PRJ_CALLBACK_DATA *);
} PRJ_CALLBACKS;
#endif
#endif
