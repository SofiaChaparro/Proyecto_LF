#!/bin/bash
# Crea en AWS Academy (Learner Lab) la máquina para correr el proyecto con docker-compose.prod.yml.
# Se pega en la terminal de la página del laboratorio (ya trae el AWS CLI con las credenciales del laboratorio).
# Crea: grupo de seguridad (22, 80, 443), instancia t3.medium Ubuntu 24.04 de 30 GB con la clave vockey,
# 2 GB de swap, Docker, el repositorio clonado y una IP elástica. Al final imprime la IP y el DOMAIN para deploy/.env.
export AWS_DEFAULT_REGION=us-east-1
AMI=$(aws ssm get-parameter --name /aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id --query Parameter.Value --output text)
VPC=$(aws ec2 describe-vpcs --filters Name=isDefault,Values=true --query 'Vpcs[0].VpcId' --output text)
SG=$(aws ec2 create-security-group --group-name dpda-web --description "dpda web" --vpc-id $VPC --query GroupId --output text)
for P in 22 80 443; do aws ec2 authorize-security-group-ingress --group-id $SG --protocol tcp --port $P --cidr 0.0.0.0/0 >/dev/null; done
cat > /tmp/userdata.sh <<'EOF'
#!/bin/bash
fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile && echo '/swapfile none swap sw 0 0' >> /etc/fstab
apt-get update && apt-get install -y git docker.io docker-compose-v2
usermod -aG docker ubuntu
systemctl enable --now docker
su - ubuntu -c "git clone https://github.com/SofiaChaparro/Proyecto_LF.git"
EOF
IID=$(aws ec2 run-instances --image-id $AMI --instance-type t3.medium --key-name vockey --security-group-ids $SG --block-device-mappings 'DeviceName=/dev/sda1,Ebs={VolumeSize=30,VolumeType=gp3}' --user-data file:///tmp/userdata.sh --tag-specifications 'ResourceType=instance,Tags=[{Key=Name,Value=dpda}]' --query 'Instances[0].InstanceId' --output text)
aws ec2 wait instance-running --instance-ids $IID
ALLOC=$(aws ec2 allocate-address --domain vpc --query AllocationId --output text)
aws ec2 associate-address --instance-id $IID --allocation-id $ALLOC >/dev/null
IP=$(aws ec2 describe-addresses --allocation-ids $ALLOC --query 'Addresses[0].PublicIp' --output text)
echo "IP elastica: $IP"; echo "DOMAIN=$(echo $IP | tr . -).sslip.io"
