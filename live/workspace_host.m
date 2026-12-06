// AppKit retains the selected folders while the gateway runs inside this process.
#import <AppKit/AppKit.h>
#import <dlfcn.h>
#import <fcntl.h>
#import <sys/socket.h>
#import <sys/stat.h>
#import <unistd.h>

static NSMutableDictionary<NSString *, NSURL *> *active;
static NSMutableDictionary<NSString *, NSDictionary *> *saved;
static NSMutableDictionary<NSString *, NSString *> *states;
static NSString *pending;
static NSOpenPanel *picker;
static NSURL *store;
static NSString *const problem = @"Mac에서 프로젝트 폴더를 다시 선택하세요.";

static BOOL allowed(NSString *path) {
    if (![path isKindOfClass:NSString.class] || !path.isAbsolutePath || path.length>2048 ||
        [path containsString:@"//"] || [path hasSuffix:@"/"] || [path isEqual:NSHomeDirectory()] ||
        [path rangeOfCharacterFromSet:NSCharacterSet.controlCharacterSet].location!=NSNotFound) return NO;
    for (NSString *part in path.pathComponents) if ([part hasPrefix:@"."]) return NO;
    NSString *setting=NSProcessInfo.processInfo.environment[@"GONGBANG_IMPORT_ROOTS"];
    NSArray *roots=setting ? [setting componentsSeparatedByString:@":"] :
        @[[NSHomeDirectory() stringByAppendingPathComponent:@"Developer"]];
    BOOL inside=NO;
    for (NSString *value in roots) {
        NSString *root=value.stringByExpandingTildeInPath;
        if (!root.length || !root.isAbsolutePath) continue;
        if ([root isEqual:path]) return NO;
        if ([path hasPrefix:[root hasSuffix:@"/"]?root:[root stringByAppendingString:@"/"]]) inside=YES;
    }
    return inside && ![path isEqual:@"/"];
}

static NSDictionary *result(NSString *status, NSString *message) {
    return @{@"status":status,@"requested":@([status isEqual:@"pending"]),@"message":message};
}

static BOOL retainFolder(NSURL *url, NSString *path) {
    if (!url.isFileURL || ![url.path isEqual:path]) return NO;
    BOOL scoped=[url startAccessingSecurityScopedResource];
    struct stat info;
    char canonicalPath[PATH_MAX];
    BOOL canonical=realpath(path.fileSystemRepresentation,canonicalPath)!=NULL &&
        strcmp(canonicalPath,path.fileSystemRepresentation)==0;
    // The unsandboxed app can also have implicit Open Panel access.
    // Always verify the selected directory independently of the scope return value.
    BOOL readable=canonical && lstat(path.fileSystemRepresentation,&info)==0 && S_ISDIR(info.st_mode) &&
        [[NSFileManager defaultManager] contentsOfDirectoryAtPath:path error:NULL]!=nil;
    if (!readable) { if(scoped)[url stopAccessingSecurityScopedResource]; return NO; }
    active[path]=url;
    return YES;
}

static BOOL persist(void) {
    NSData *data=[NSPropertyListSerialization dataWithPropertyList:saved format:NSPropertyListBinaryFormat_v1_0 options:0 error:NULL];
    return data && [data writeToURL:store options:NSDataWritingAtomic error:NULL] &&
        chmod(store.fileSystemRepresentation,0600)==0;
}

static NSDictionary *bookmark(NSURL *url) {
    for (NSNumber *kind in @[@(NSURLBookmarkCreationWithSecurityScope),@0]) {
        NSData *data=[url bookmarkDataWithOptions:kind.unsignedIntegerValue includingResourceValuesForKeys:nil relativeToURL:nil error:NULL];
        if (data) return @{@"data":data,@"scoped":@(kind.unsignedIntegerValue!=0)};
    }
    return nil;
}

static void restore(void) {
    id records=[NSDictionary dictionaryWithContentsOfURL:store];
    if ([records isKindOfClass:NSDictionary.class]) [saved addEntriesFromDictionary:records];
    BOOL changed=NO;
    for (NSString *path in saved.allKeys) {
        id row=saved[path];
        if (!allowed(path) || ![row isKindOfClass:NSDictionary.class] || ![row[@"data"] isKindOfClass:NSData.class]) continue;
        BOOL stale=NO;
        NSURLBookmarkResolutionOptions flags=NSURLBookmarkResolutionWithoutUI|NSURLBookmarkResolutionWithoutMounting;
        if ([row[@"scoped"] boolValue]) flags|=NSURLBookmarkResolutionWithSecurityScope;
        NSURL *url=[NSURL URLByResolvingBookmarkData:row[@"data"] options:flags relativeToURL:nil bookmarkDataIsStale:&stale error:NULL];
        if (!url || !retainFolder(url,path)) { states[path]=@"error";continue; }
        states[path]=@"approved";
        if (stale) { NSDictionary *renewed=bookmark(url); if (renewed) {saved[path]=renewed;changed=YES;} }
    }
    if (changed) persist();
}

static void presentPicker(void) {
    [NSApp setActivationPolicy:NSApplicationActivationPolicyRegular];
    if (@available(macOS 14.0,*)) [NSApp activate]; else [NSApp activateIgnoringOtherApps:YES];
    [picker makeKeyAndOrderFront:nil];
}

static NSDictionary *handle(NSDictionary *input) {
    NSString *path=input[@"directory"], *action=input[@"action"];
    BOOL setup=[@"setup" isEqual:action];
    if (!allowed(path) || (!setup && ![@"request" isEqual:action] && ![@"status" isEqual:action]))
        return result(@"error",@"등록된 개발 폴더를 확인하세요.");
    NSString *state=states[path]?:@"idle";
    NSDictionary *messages=@{@"idle":@"Mac에서 원본 폴더를 선택할 수 있습니다.",@"approved":@"Mac에서 폴더 선택을 확인했습니다.",
        @"pending":@"Mac의 공방 창에서 이 프로젝트 폴더를 선택하세요.",@"cancelled":@"폴더 선택을 취소했습니다.",@"error":problem};
    if (![action isEqual:@"status"] && [state isEqual:@"pending"] && picker) presentPicker();
    if ([action isEqual:@"status"] || [state isEqual:@"pending"] || [state isEqual:@"approved"])
        return result(state,messages[state]);
    if (pending) return result(@"error",@"Mac에서 열려 있는 다른 공방 폴더 선택을 먼저 마치세요.");
    states[path]=@"pending";pending=path;
    dispatch_async(dispatch_get_main_queue(), ^{
        [NSApp setActivationPolicy:NSApplicationActivationPolicyRegular];
        picker=[NSOpenPanel openPanel];
        picker.title=@"공방 프로젝트 원본 폴더 연결";
        picker.message=[NSString stringWithFormat:@"공방에서 소스와 터미널을 열 폴더를 선택하세요.\n%@",path];
        picker.prompt=@"이 폴더 연결";picker.canChooseDirectories=YES;picker.canChooseFiles=NO;
        picker.canCreateDirectories=setup;picker.allowsMultipleSelection=NO;picker.resolvesAliases=NO;
        NSURL *target=[NSURL fileURLWithPath:path isDirectory:YES];
        picker.directoryURL=setup && ![NSFileManager.defaultManager fileExistsAtPath:path]?target.URLByDeletingLastPathComponent:target;
        [picker beginWithCompletionHandler:^(NSModalResponse response){
            if(response!=NSModalResponseOK){states[path]=@"cancelled";}
            else {
                NSURL *url=picker.URL;
                NSDictionary *record=nil;
                if (url && [url.path isEqual:path] && retainFolder(url,path)) record=bookmark(url);
                if(record) {
                    saved[path]=record;
                    states[path]=persist()?@"approved":@"error";
                } else states[path]=@"error";
            }
            pending=nil;picker=nil;
            [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];
        }];
        presentPicker();
    });
    return result(@"pending",messages[@"pending"]);
}

static void listenIPC(int fd) {
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0), ^{
        char bytes[16384];
        while (1) @autoreleasepool {
            ssize_t len=recv(fd,bytes,sizeof(bytes),0);
            if(len<=0)break;
            id input=[NSJSONSerialization JSONObjectWithData:[NSData dataWithBytes:bytes length:len] options:0 error:NULL];
            if(![input isKindOfClass:NSDictionary.class] || ![input[@"id"] isKindOfClass:NSString.class])continue;
            __block NSMutableDictionary *reply;
            dispatch_sync(dispatch_get_main_queue(), ^{reply=[handle(input) mutableCopy];});
            reply[@"id"]=input[@"id"];
            NSData *data=[NSJSONSerialization dataWithJSONObject:reply options:0 error:NULL];
            if(data)send(fd,data.bytes,data.length,0);
        }
    });
}

int main(int argc, char **argv) {
    @autoreleasepool {
        umask(0077);
        NSDictionary *env=NSProcessInfo.processInfo.environment;
        if (!env[@"GONGBANG_OWNER"] || !env[@"GONGBANG_ORIGIN"]) return 64;
        NSString *directory=env[@"GONGBANG_DATA"]?:[NSHomeDirectory() stringByAppendingPathComponent:@"Library/Application Support/Gongbang/data"];
        if(![[NSFileManager defaultManager] createDirectoryAtPath:directory withIntermediateDirectories:YES attributes:@{NSFilePosixPermissions:@0700} error:NULL])return 73;
        store=[NSURL fileURLWithPath:[directory stringByAppendingPathComponent:@"folder-bookmarks.plist"]];
        active=[NSMutableDictionary new];saved=[NSMutableDictionary new];states=[NSMutableDictionary new];
        NSBundle *bundle=NSBundle.mainBundle;
        NSString *framework=[bundle objectForInfoDictionaryKey:@"GongbangPythonLibrary"];
        NSString *executable=[bundle objectForInfoDictionaryKey:@"GongbangPythonExecutable"];
        NSString *server=[bundle.resourcePath stringByAppendingPathComponent:@"live/server.py"];
        void *library=dlopen(framework.fileSystemRepresentation,RTLD_NOW|RTLD_GLOBAL);
        if(!library){fprintf(stderr,"공방 Python 프레임워크를 열 수 없습니다.\n");return 70;}
        int (*pythonMain)(int,char **)=dlsym(library,"Py_BytesMain");
        if(!pythonMain)return 70;
        int pair[2];
        if(socketpair(AF_UNIX,SOCK_DGRAM,0,pair)!=0)return 71;
        for(int i=0;i<2;i++)fcntl(pair[i],F_SETFD,FD_CLOEXEC);
        setenv("GONGBANG_CONSENT_FD",[[NSString stringWithFormat:@"%d",pair[1]] UTF8String],1);
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];
        restore();
        listenIPC(pair[0]);
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0), ^{
            @autoreleasepool {
                // Pass the real Apple interpreter as argv[0] for gateway child processes.
                char *args[]={strdup(executable.fileSystemRepresentation),strdup("-E"),strdup("-s"),strdup("-B"),strdup(server.fileSystemRepresentation),NULL};
                int status=pythonMain(5,args);
                _exit(status);
            }
        });
        [NSApp run];
    }
    return 0;
}
