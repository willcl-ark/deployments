{
  disko.devices.disk = {
    system = {
      type = "disk";
      # Replace both device IDs after verifying model, capacity and serial.
      device = "/dev/disk/by-id/REPLACE_WITH_NEW_OS_DISK_ID";
      content = {
        type = "gpt";
        partitions = {
          ESP = {
            size = "1G";
            type = "EF00";
            content = {
              type = "filesystem";
              format = "vfat";
              mountpoint = "/boot";
              mountOptions = [ "umask=0077" ];
            };
          };
          root = {
            size = "100%";
            content = {
              type = "filesystem";
              format = "ext4";
              mountpoint = "/";
            };
          };
        };
      };
    };
    secondary = {
      type = "disk";
      device = "/dev/disk/by-id/REPLACE_WITH_EXISTING_1TB_DISK_ID";
      content = {
        type = "gpt";
        partitions.data = {
          size = "100%";
          content = {
            type = "filesystem";
            format = "ext4";
            mountpoint = "/mnt/bench-secondary";
          };
        };
      };
    };
  };
}
