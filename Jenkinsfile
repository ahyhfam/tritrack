pipeline {
    agent { label 'tritrack-macos-arm64' }
    options { disableConcurrentBuilds(); skipDefaultCheckout() }
    triggers { pollSCM('* * * * *') }
    stages {
        stage('Checkout main') {
            steps {
                checkout scm
                sh 'test "$(git rev-parse HEAD)" = "$(git rev-parse refs/remotes/origin/main)"'
            }
        }
        stage('Test and deploy') {
            steps { sh './scripts/deploy.sh jenkins' }
        }
    }
}
